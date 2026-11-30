"""H12 server invariants. Synthetic faults are not Chrome connectivity tests."""
from pathlib import Path
import sys


def run():
    sys.path.insert(0, str(Path(sys.argv[3]) / 'backend/evals'))
    from place_suggestion_tests import run as place_run

    def cases(env):
        from unittest.mock import patch
        from uuid import uuid4, UUID
        import os
        from auth_context import AuthPrincipal
        from models import Message, Recommendation, AgentAction, DailyLifeEvent, GoalProgressEvent

        def completed(c):
            env['flow'](c)
            calls=[];request=uuid4()
            response=c.recommend('독서할 장소를 추천해줘.', reasoner=env['choose'](c,calls), request=request)
            before=c.fingerprint();count=len(calls)
            with patch.dict(os.environ, NOIE_CHAT_RECOVERY_ENABLED='1'):
                restored=c.post(f'/chat/requests/{request}/recover', {})
                c.assertEqual(restored,response);c.assertEqual(c.fingerprint(),before)
                again=c.post(f'/chat/requests/{request}/recover', {})
                c.assertEqual(again,response);c.assertEqual(c.fingerprint(),before)
            c.assertEqual(len(calls),count)
            c.assertEqual(len(c.rows(Recommendation)),1)
            c.assertEqual(len(c.rows(DailyLifeEvent)),0);c.assertEqual(len(c.rows(GoalProgressEvent)),0)
            c.observations.append(dict(recovery_model_calls=0,duplicate_recommendations=0,unchanged_snapshot=True))

        def stale(c):
            pref,_,_=env['flow'](c);request=uuid4()
            c.recommend('독서할 장소를 추천해줘.',reasoner=env['choose'](c,[]),request=request)
            with c.factory() as db:
                db.get(Message,pref.message_id).content='이전 장소 선호 원문을 변경했어.';db.commit()
            before=c.fingerprint()
            with patch.dict(os.environ,NOIE_CHAT_RECOVERY_ENABLED='1'):
                result=c.post(f'/chat/requests/{request}/recover',{},409)
                c.assertNotIn('Atlas',str(result))
            c.assertEqual(c.fingerprint(),before)

        def other_owner(c):
            env['flow'](c);request=uuid4()
            c.recommend('독서할 장소를 추천해줘.',reasoner=env['choose'](c,[]),request=request)
            before=c.fingerprint();old=c.principal;c.principal=AuthPrincipal(uuid4())
            try:
                with patch.dict(os.environ,NOIE_CHAT_RECOVERY_ENABLED='1'):
                    response=c.call('POST',f'/chat/requests/{request}/recover',{})
                    c.assertIn(response.status_code,(403,404,409));c.assertNotIn('Atlas',response.text)
            finally:c.principal=old
            c.assertEqual(c.fingerprint(),before)

        return dict(HB01_precommit=lambda c:env['recovery_case'](c,'precommit'),
                    HB02_assistant_rollback=lambda c:env['recovery_case'](c,'assistant'),
                    HB03_completed_lookup=completed,HB04_stale_lookup=stale,HB05_owner=other_owner)
    return place_run(cases)


if __name__ == '__main__':
    if '--child' in sys.argv:raise SystemExit(run())
    from behavior_reply_safety_tests import parent
    raise SystemExit(parent(__file__))
