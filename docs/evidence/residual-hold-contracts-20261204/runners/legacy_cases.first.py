"""New legacy-gap interactions on existing RAM/ASGI; never restore guessed hashes."""
from pathlib import Path
import sys


def extend(previous,env):
    from uuid import UUID
    from sqlalchemy import select
    from models import AgentAction,Message,ObjectIdentity,ObjectAlias
    from models.thing_report import ThingReport,ThingReportRevision
    from agent.thing_report_parser import parse
    from agent.thing_report_service import current
    from agent.lv4.object_context import read as read_context
    from agent.object_dialogue import stamp

    def record(c,ids,label):
        text=label+'\uc740 \ubc1c\uc5f4 \ub54c\ubb38\uc5d0 \ubd88\ud3b8\ud588\uc5b4.'
        mid=str(c.message(text))
        payload=parse(text)
        c.assertIsNotNone(payload)
        args=dict(identity_id=ids['identity_id'],identity_revision=1,target_span=dict(start=0,end=len(label)),payload=payload.model_dump(mode='json'))
        plans=c.request('/agent/tool-plan',dict(actions=[dict(type='object',intent='record_thing_report',mode='record',
            reason='Synthetic current report',confidence=1,requires_confirmation=False,execution_order=1,arguments=args)]))['plans']
        action=c.request('/agent/actions/plan',dict(user_id=str(c.uid),conversation_id=str(c.cid),message_id=mid,plans=plans),201)[0]
        return c.execute(action)['action']['result']['data']['report_id']

    def view(c,rid):
        with c.factory() as db:return current(db,c.uid,UUID(rid))

    def legacy(c):
        label='\ubcf4\uad00\uae30\uae30'
        _,ids,_=c.identity(label)
        rid=record(c,ids,label)
        mid=str(c.message('\uc774 \uc0ac\ubb3c\uc758 \ubcc4\uce6d\uc744 \ub808\uac70\uc2dc \ubcc4\uce6d\uc73c\ub85c \uc815\ud560\uac8c.'))
        action=c.approved('add_thing_identity_alias',dict(identity_id=ids['identity_id'],expected_revision=1,
            alias='\ub808\uac70\uc2dc \ubcc4\uce6d',naming_basis='user_label'),mid)['action']
        c.assertEqual(c.read(ids['identity_id'])['revision'],2)
        return ids,rid,action

    def gap(c,action):
        # One newly generated synthetic history only; original Message/receipt stay unchanged.
        with c.factory() as db:
            row=db.scalar(select(AgentAction).where(AgentAction.action_id==UUID(action['action_id'])))
            meta=dict(row.metadata_)
            c.assertIn('thing_request_source_binding',meta)
            del meta['thing_request_source_binding']
            row.metadata_=meta;db.commit()

    def no_backfill(c,action):
        with c.factory() as db:
            row=db.scalar(select(AgentAction).where(AgentAction.action_id==UUID(action['action_id'])))
            c.assertNotIn('thing_request_source_binding',row.metadata_)
            c.assertEqual(row.status,'completed')
            c.assertEqual(row.result,action['result'])

    def revision(c,rid,label,operation):
        before=view(c,rid)
        text=('\uc774 \uc0ac\ubb3c \uae30\uc5b5\uc744 \ucca0\ud68c\ud560\uac8c.' if operation=='withdraw' else label+'\uc740 \uc18c\uc74c \ub54c\ubb38\uc5d0 \ubd88\ud3b8\ud588\uc5b4.')
        mid=str(c.message(text))
        args=dict(identity_id=before['identity_id'],report_id=rid,expected_revision=before['revision'],expected_digest=before['digest'],operation=operation)
        if operation=='correct':
            with c.factory() as db:version=db.get(ObjectIdentity,UUID(before['identity_id'])).revision
            args['replacement']=dict(identity_id=before['identity_id'],identity_revision=version,
                target_span=dict(start=0,end=len(label)),payload=parse(text).model_dump(mode='json'))
        return c.plan('revise_thing_report',args,mid)

    def approve(c,action,expected=200):
        with c.factory() as db:
            token=stamp(db.scalar(select(AgentAction).where(AgentAction.action_id==UUID(action['action_id']))))
        return c.request('/agent/actions/'+action['action_id']+'/confirm',dict(user_id=str(c.uid),
            confirmation_id=action['confirmation_id'],preview_digest=token),expected)

    def read_gap(c):
        ids,rid,action=legacy(c)
        with c.factory() as db:original=db.get(ThingReport,UUID(rid)).payload
        gap(c,action);before=c.fingerprint()
        c.request('/objects/things/read',dict(identity_id=ids['identity_id']),404)
        catalog=c.request('/objects/things/search',dict(query='\ub808\uac70\uc2dc \ubcc4\uce6d'))
        c.assertEqual(catalog['identities'],[])
        replay=c.request('/agent/actions/'+action['action_id']+'/execute',dict(user_id=str(c.uid)),409)
        c.assertEqual(before,c.fingerprint())
        with c.factory() as db:c.assertEqual(db.get(ThingReport,UUID(rid)).payload,original)
        no_backfill(c,action)
        c.observations.append(dict(legacy_gap='thing_request_source_binding absent; synthetic only',
            read=404,completed_action_reuse=409,legacy_not_promoted=True,audit_preserved=True,no_writes=True,
            real_historical_data_inspection='NOT_RUN'))

    def pending_and_approved(c):
        ids,rid,action=legacy(c)
        pending=revision(c,rid,'\ubcf4\uad00\uae30\uae30','correct')
        approved=approve(c,revision(c,rid,'\ubcf4\uad00\uae30\uae30','withdraw'))
        gap(c,action);before=c.fingerprint()
        approve(c,pending,409)
        c.request('/agent/actions/'+approved['action_id']+'/execute',dict(user_id=str(c.uid)),409)
        c.assertEqual(c.rows(ThingReportRevision),[])
        c.assertEqual(before,c.fingerprint())
        no_backfill(c,action)
        c.observations.append(dict(pending_correction_confirmation=409,already_approved_withdraw_execution=409,
            revision_rows=0,audit_preserved=True,
            support_limit='invalid legacy origin cannot be corrected/withdrawn through normal trusted-history commands without a policy decision'))

    def independent(c):
        bad,rid,action=legacy(c);gap(c,action)
        label='\uc791\uc5c5\uae30\uae30'
        _,good,_=c.identity(label)
        good_rid=record(c,good,label)
        catalog=c.request('/objects/things/search',dict(query=None))
        ids={v['identity_id'] for v in catalog['identities']}
        c.assertIn(good['identity_id'],ids);c.assertNotIn(bad['identity_id'],ids)
        with c.factory() as db:
            context=read_context(db,c.uid,label+'\uc758 \uc0ac\uc6a9 \uacbd\ud5d8\uc740 \ubb50\uc57c?')
        c.assertEqual(len(context),1)
        c.assertEqual(context[0]._origin['identity'],good['identity_id'])
        c.assertNotIn(bad['identity_id'],str(context[0].model_dump()))
        correct=revision(c,good_rid,label,'correct')
        c.execute(approve(c,correct))
        c.assertIn('\uc18c\uc74c',str(c.read(good['identity_id'])['reports']))
        c.execute(approve(c,revision(c,good_rid,label,'withdraw')))
        c.assertEqual(len(c.rows(ThingReportRevision)),2)
        with c.factory() as db:
            c.assertEqual(read_context(db,c.uid,label+'\uc758 \uc0ac\uc6a9 \uacbd\ud5d8\uc740 \ubb50\uc57c?'),[])
            c.assertEqual(db.get(ThingReport,UUID(rid)).payload['facts'][0]['value'],'negative')
        c.assertEqual(c.read(good['identity_id'])['reports'][0]['facts'],[])
        no_backfill(c,action)
        c.observations.append(dict(invalid_legacy_identity_excluded=True,independent_valid_read=True,
            independent_correct_and_withdraw=True,revision_rows=2,current_context_after_withdraw=[],
            invalid_history_preserved=True,model_inference='NOT_RUN'))

    return dict(OL01=read_gap,OL02=pending_and_approved,OL03=independent)


if __name__=='__main__':
    sys.path.insert(0,str(Path(sys.argv[3])/'backend/evals'))
    from d2_object_acceptance_tests import run
    raise SystemExit(run(extend))
