"""Explicit typed Daily correction source; materialized only on confirmation."""
from uuid import UUID,uuid4
from models import Conversation,Message
from memory_use_policy_service import digest

KEY='daily_revision_input_v1'
SOURCE='daily_revision_private_source_v1'

def visible_conversation(model=Conversation):
    return model.metadata_[SOURCE].as_string().is_(None)

def draft(owner,action_id,args):
    return dict(schema='daily-revision-input-v1',user_id=str(owner),action_id=str(action_id),
        daily_id=str(args.daily_life_event_id),text_sha256=digest(args.summary),message_id=None,conversation_id=None)

def validate(action,args,binding):
    if KEY not in action.metadata_:return None
    value=action.metadata_[KEY]
    expected=draft(action.user_id,action.action_id,args)
    if not isinstance(value,dict) or set(value)!=set(expected) or args.operation!='correct':
        raise ValueError('daily_input_binding_invalid')
    if any(value[k]!=expected[k] for k in expected if k not in ('message_id','conversation_id')):
        raise ValueError('daily_input_binding_changed')
    if value['message_id'] is None:
        if value['conversation_id'] is not None or action.message_id is not None or action.conversation_id is not None or action.confirmation_status=='confirmed':
            raise ValueError('daily_input_source_missing')
    else:
        try:mid=UUID(value['message_id']);cid=UUID(value['conversation_id'])
        except (ValueError,TypeError,AttributeError):raise ValueError('daily_input_source_invalid') from None
        from memory_use_policy_service import content_hash
        if mid!=action.message_id or cid!=action.conversation_id or not any(
                g.get('message_id')==str(mid) and g.get('content_sha256')==content_hash(args.summary) for g in binding['sources']):
            raise ValueError('daily_input_source_changed')
    return value

def bind(values,args,text,existing=None):
    if text is None:
        if existing is not None and KEY in existing.metadata_:raise ValueError('daily_input_required')
        return False
    if text!=args.summary or args.operation!='correct' or values['message_id'] is not None or values['conversation_id'] is not None:
        raise ValueError('daily_input_mismatch')
    candidate=draft(values['user_id'],values['action_id'],args)
    if existing is not None:
        from agent.daily_revision_service import action_binding
        old_args,old_binding=action_binding(existing)
        prior=validate(existing,old_args,old_binding)
        if prior is None or any(prior[k]!=candidate[k] for k in candidate if k not in ('message_id','conversation_id')):
            raise ValueError('daily_input_request_changed')
        candidate=prior.copy()
        values['message_id']=existing.message_id;values['conversation_id']=existing.conversation_id
    values['metadata'][KEY]=candidate
    return True

def materialize(db,action,args,binding,value):
    if value is None or value['message_id'] is not None:return
    # Existing locked confirmation transaction; never commit these rows separately.
    marker=dict(action_id=str(action.action_id),daily_id=str(args.daily_life_event_id),user_id=str(action.user_id))
    cid=uuid4();mid=uuid4()
    db.add(Conversation(id=cid,user_id=action.user_id,title='Daily correction',metadata_={SOURCE:marker}))
    db.flush()
    db.add(Message(id=mid,conversation_id=cid,user_id=action.user_id,role='user',content=args.summary,metadata_={SOURCE:marker}))
    db.flush()
    from agent.daily_revision_service import sources,KEY as REVISION_KEY
    # Existing grants were just checked/locked by confirm(); only the new source
    # needs another bounded read, not a second validation of all old sources.
    fresh=sources(db,action.user_id,[],new_ids=(mid,),strict=True,fact_ids=(mid,),private_authority=marker)
    grants=sorted(binding['sources']+fresh,key=lambda g:g['message_id'])
    action.conversation_id=cid;action.message_id=mid
    action.metadata_={**action.metadata_,KEY:{**value,'message_id':str(mid),'conversation_id':str(cid)},
        REVISION_KEY:{**binding,'sources':grants}}
