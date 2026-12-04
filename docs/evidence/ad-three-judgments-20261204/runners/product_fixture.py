"""Synthetic setup via existing Gateway/approval/Executor APIs, never direct links."""
from uuid import UUID, uuid4


class ProductFixture:
    def __init__(self, env, uid, cid):
        self.e,self.uid,self.cid=env,uid,cid
        self.client,self.factory=env['client'],env['factory']
        self.log=[]
        env['OUT'].setdefault('fixture_setups',[]).append(self.log)

    def post(self,path,body,expected=200):
        r=self.client.post(path,json=body)
        self.log.append(dict(path=path,body=body,status=r.status_code,response=r.json()))
        assert r.status_code==expected,(path,r.status_code,r.json())
        return r.json()

    def message(self,text):
        from models import Message
        with self.factory() as db:
            m=Message(user_id=self.uid,conversation_id=self.cid,role='user',content=text,metadata_={'synthetic':True})
            db.add(m);db.commit();return str(m.id)

    def plan(self,kind,intent,mode,args,mid,approve=False):
        plans=self.post('/agent/tool-plan',dict(actions=[dict(type=kind,intent=intent,mode=mode,
            reason='Explicit synthetic fixture request',confidence=.95,requires_confirmation=approve,execution_order=1,arguments=args)]))['plans']
        row=self.post('/agent/actions/plan',dict(user_id=str(self.uid),conversation_id=str(self.cid),message_id=mid,plans=plans),201)[0]
        return row

    def apply(self,row):
        if row['status']=='pending_confirmation':
            self.post(f"/agent/actions/{row['action_id']}/execute",dict(user_id=str(self.uid)),409)
            body=dict(user_id=str(self.uid),confirmation_id=row['confirmation_id'])
            # Object report revisions require the server preview snapshot. Other
            # existing tools bind their own confirmation object.
            if row.get('tool_name')=='revise_thing_report':
                from models import AgentAction
                from sqlalchemy import select
                from agent.object_dialogue import stamp
                with self.factory() as db:snapshot=stamp(db.scalar(select(AgentAction).where(AgentAction.action_id==UUID(row['action_id']))))
                body['preview_digest']=snapshot
            row=self.post(f"/agent/actions/{row['action_id']}/confirm",body)
        done=self.post(f"/agent/actions/{row['action_id']}/execute",dict(user_id=str(self.uid)))['action']
        assert done['status']=='completed',done
        return done

    def operate(self,kind,intent,mode,args,text,approve=False):
        return self.apply(self.plan(kind,intent,mode,args,self.message(text),approve))

    def identity(self,label):
        from sqlalchemy import select
        from models import Activity
        mid=self.message('기타 연습했어')
        self.apply(self.plan('daily_life','record_daily_trace','record',dict(summary='기타 연습했어',category=None),mid))
        with self.factory() as db:activity=db.scalar(select(Activity).where(Activity.message_id==UUID(mid)))
        mention=self.apply(self.plan('object','save_object_mention','execute',dict(activity_id=str(activity.id),kind='thing',label='기타',source_span=dict(start=0,end=2)),mid,True))
        row=self.apply(self.plan('object','create_object_identity_from_mention','execute',dict(mention_id=mention['result']['data']['mention_id'],alias=label,naming_basis='user_label'),mid,True))
        return row['result']['data']

    def report(self,ids,text):
        from agent.thing_report_schemas import RECORD
        from agent.thing_report_parser import parse
        label='노트북' if '노트북' in text else '업무기기' if '업무기기' in text else '희망기기'
        start=text.index(label);payload=parse(text)
        assert payload is not None,text
        args=dict(identity_id=ids['identity_id'],identity_revision=1,target_span=dict(start=start,end=start+len(label)),payload=payload.model_dump(mode='json'))
        return self.operate('object',RECORD,'record',args,text)['result']['data']['report_id']

    def revise(self,rid,operation,text,target=None):
        from agent.thing_report_service import current
        from agent.thing_report_schemas import REVISE
        with self.factory() as db:v=current(db,self.uid,UUID(rid))
        args=dict(identity_id=v['identity_id'],report_id=rid,expected_revision=v['revision'],expected_digest=v['digest'],operation=operation)
        if target:args.update(target_identity_id=target['identity_id'],target_identity_revision=1)
        return self.operate('object',REVISE,'execute',args,text,True)

    def place(self,text,kind='preference',name='Atlas',preference='like'):
        from sqlalchemy import select
        from models import PlaceEvent
        mid=self.message(text)
        args=dict(place_name=name,kind=kind,preference=preference if kind=='preference' else None,occurred_at=None)
        if '독서' in text:
            at=text.index(name);purpose=text.index('독서')
            args['report_spans']=dict(statement=dict(start=0,end=len(text)),target=dict(start=at,end=at+len(name)),purpose=dict(start=purpose,end=purpose+2))
        self.apply(self.plan('place','record_place_event','record',args,mid))
        with self.factory() as db:return str(db.scalar(select(PlaceEvent.id).where(PlaceEvent.message_id==UUID(mid))))

    def place_manage(self,pid,op,text,link_revision=0,**extra):
        return self.operate('place','manage_place_memory','execute',dict(place_event_id=pid,operation=op,
            expected_link_revision=link_revision,expected_report_revision=0,**extra),text,True)
