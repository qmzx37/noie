"""기존 불변 plan/application 이력과 fenced Executor를 연결합니다."""
from datetime import datetime,timezone
from uuid import UUID
from sqlalchemy import select
from database import SessionLocal
from account_write_guard import require_active_account_for_write
from models import AgentAction,ObjectIdentity,ObjectMention,ObjectMentionIdentityLink as Link,Message,Conversation
from models.thing_identity_transition import ThingIdentityTransition as Plan,ThingIdentityTransitionItem as PlanItem
from models.thing_transition_application import ThingTransitionApplication as Application,ThingTransitionApplicationItem as Item
from agent.thing_transition_service import persist_transition_plan
from agent.thing_transition_schemas import PREPARE_TOOL,digest
from agent.thing_apply_schemas import APPLY_TOOL,ApplyTransitionArguments
from agent.thing_correction_service import validate_action,exact_plan
from agent.executor_registry import ExecutorResult


def thing_transition_executor(context,*,before_commit=None):
    owner=UUID(context.user_id);aid=UUID(context.action_id)
    with SessionLocal() as db:
        if context.tool_name==PREPARE_TOOL:
            action=db.scalar(select(AgentAction).where(AgentAction.action_id==aid,AgentAction.user_id==owner))
            if action is None:raise ValueError('thing_attempt_fenced')
            validate_action(db,action)
            receipt=persist_transition_plan(db,user_id=owner,action_id=aid,attempt_count=context.attempt_count,before_commit=before_commit)
            return ExecutorResult(outcome='thing_transition_prepared',data=receipt.model_dump(mode='json'))
        try:
            require_active_account_for_write(db,owner)
            action=db.scalar(select(AgentAction).where(AgentAction.action_id==aid,AgentAction.user_id==owner).with_for_update().execution_options(populate_existing=True))
            if action is None or (action.tool_name,context.tool_name,action.status,action.attempt_count)!=(APPLY_TOOL,APPLY_TOOL,'processing',context.attempt_count):raise ValueError('thing_attempt_fenced')
            args=ApplyTransitionArguments.model_validate(action.arguments)
            header=db.scalar(select(Plan).where(Plan.id==args.transition_id,Plan.user_id==owner))
            if header is None:raise ValueError('thing_plan_unavailable')
            ids={header.source_identity_id,header.target_identity_id}
            locked=list(db.scalars(select(ObjectIdentity.id).where(ObjectIdentity.id.in_(ids),ObjectIdentity.user_id==owner).order_by(ObjectIdentity.id).with_for_update()))
            if len(locked)!=2:raise ValueError('thing_owner_unavailable')
            validate_action(db,action)
            saved=db.scalar(select(Application).where(Application.agent_action_id==action.id))
            if saved:
                from agent.thing_effective_service import application_receipt
                data=application_receipt({c.name:getattr(saved,c.name) for c in Application.__table__.columns}).model_dump(mode='json')
                return ExecutorResult(outcome='thing_link_corrected',data={**data,'reused':True})
            author=db.get(AgentAction,header.agent_action_id);plan=exact_plan(author.arguments);requested=plan.items[0]
            old=db.scalar(select(Link).where(Link.id==requested.record_id,Link.user_id==owner).with_for_update())
            if old is None or old.status!='active' or old.identity_id!=header.source_identity_id:raise ValueError('thing_link_changed')
            mention=db.scalar(select(ObjectMention).where(ObjectMention.id==old.mention_id,ObjectMention.user_id==owner).with_for_update())
            if mention is None:raise ValueError('thing_mention_unavailable')
            for model,keys in ((Conversation,{mention.conversation_id,action.conversation_id,author.conversation_id}),
                (Message,{mention.message_id,action.message_id,author.message_id})):
                rows=list(db.scalars(select(model.id).where(model.id.in_(keys),model.user_id==owner).order_by(model.id).with_for_update()))
                if len(rows)!=len(keys):raise ValueError('thing_source_unavailable')
            old.status='superseded';db.flush()
            new=Link(user_id=owner,identity_id=header.target_identity_id,mention_id=old.mention_id,agent_action_id=action.id,
                supersedes_link_id=old.id,basis='user_confirmed')
            db.add(new);db.flush()
            for identity in db.scalars(select(ObjectIdentity).where(ObjectIdentity.id.in_(ids))):identity.revision+=1
            applied=Application(user_id=owner,transition_id=header.id,agent_action_id=action.id,source_identity_id=header.source_identity_id,
                target_identity_id=header.target_identity_id,source_before_revision=args.source_revision,source_after_revision=args.source_revision+1,
                target_before_revision=args.target_revision,target_after_revision=args.target_revision+1,plan_digest=args.plan_digest,
                approval_digest=action.metadata_['thing_apply_binding'],source_digest=action.metadata_['thing_apply_source_binding'],completed_at=datetime.now(timezone.utc))
            db.add(applied);db.flush()
            prepared_item=db.scalar(select(PlanItem).where(PlanItem.transition_id==header.id))
            db.add(Item(application_id=applied.id,user_id=owner,transition_item_id=prepared_item.id,old_link_id=old.id,new_link_id=new.id,
                before_identity_id=header.source_identity_id,after_identity_id=header.target_identity_id,ordinal=0));db.flush()
            from agent.thing_effective_service import application_receipt,replay_effective_history
            data=application_receipt({c.name:getattr(applied,c.name) for c in Application.__table__.columns}).model_dump(mode='json')
            action.metadata_={**action.metadata_,'thing_apply_receipt':data};db.flush()
            replay_effective_history(db,owner,header.source_identity_id,require_finalized=False)
            if before_commit:before_commit()
            db.commit()
            return ExecutorResult(outcome='thing_link_corrected',data={**data,'reused':False})
        except Exception:
            db.rollback();raise ValueError('thing_link_correction_rejected') from None
