"""Captured-response replay only. Never imports an API client or reads credentials."""
import json,socket
from pathlib import Path
from types import SimpleNamespace

R=Path('C:/Users/qmzx3/noie-worktrees/ad-integration-20261130')
RAW=R/'docs/evidence/ad-live-resume-20261201/raw/api/API_LEDGER.json'
ORIGINAL=json.loads(RAW.read_text(encoding='utf8'))
QUEUE=[x for x in ORIGINAL['attempts'] if x['kind']=='generation' and x['index']>=30]
STATE={'attempts':[],'halt':None}
MODEL='gpt-6-luna'
OUTBOUND=[]
def denied(*args,**kwargs):
    OUTBOUND.append('blocked_socket_connection')
    raise AssertionError('network forbidden during offline replay')
socket.create_connection=denied
socket.socket.connect=denied
class VerificationStopped(RuntimeError):pass
def summary():return dict(real_api_requests=0,captured_callbacks=len(STATE['attempts']),remaining_captured=len(QUEUE),outbound_attempts=len(OUTBOUND))
class LunaClient:
    max_retries=0
    def __init__(self,**kwargs):self.responses=self
    def with_options(self,**kwargs):return self
    def close(self):pass
    def create(self,**request):
        if not QUEUE:raise VerificationStopped('captured_sequence_ended_at_original_budget_stop')
        row=QUEUE.pop(0)
        schema=lambda r:r.get('text',{}).get('format',{}).get('name','plain')
        assert schema(request)==schema(row['request']),'replay role order changed'
        actual=request['input'][-1]['content'];original=row['request']['input'][-1]['content']
        output=row['output_text'];remapped={}
        if schema(request)=='memory_relevance_selection':
            new,old=json.loads(actual),json.loads(original)
            assert new['current_user_input']==old['current_user_input']
            by_text={c['content']:c['memory_id'] for c in new['memory_candidates']}
            assert len(by_text)==len(new['memory_candidates'])
            assert set(by_text)=={c['content'] for c in old['memory_candidates']}
            remapped={c['memory_id']:by_text[c['content']] for c in old['memory_candidates']}
            parsed=json.loads(output)
            for choice in parsed:choice['memory_id']=remapped[choice['memory_id']]
            output=json.dumps(parsed,ensure_ascii=False)
        elif schema(request) in {'noie_orchestrator_routing','noie_lv4_recommendation'}:
            assert json.loads(actual)['current_user_utterance']==json.loads(original)['current_user_utterance']
        elif schema(request)=='memory_extraction':assert actual==original
        elif schema(request)=='emotion_analysis':assert actual==original
        STATE['attempts'].append(dict(original_index=row['index'],schema=schema(request),memory_uuid_rebinding=remapped,
            request=request,output_text=output,scope='offline captured replay, not fresh model inference'))
        usage=SimpleNamespace(**row['usage'])
        usage.model_dump=lambda **kwargs:row['usage']
        return SimpleNamespace(status=row['status'],model=MODEL,output_text=output,usage=usage)
