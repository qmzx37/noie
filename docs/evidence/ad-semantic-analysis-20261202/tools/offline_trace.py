"""Observe replay RAM bridge/source diagnostics without changing product behavior."""
import json
from pathlib import Path
H=Path(__file__).resolve().parent
TRACE=[]
def persist():
    (H/'PROVIDER_TRACE.json').write_text(json.dumps(TRACE,ensure_ascii=False,indent=2,default=str),encoding='utf8')
def install():
    import agent.lv4.context_bridge as bridge
    import agent.lv4.read_providers as read
    original=bridge.Lv4ContextBridge.build
    def build(self,**kwargs):
        result=original(self,**kwargs)
        TRACE.append(dict(stage='bridge',question=kwargs['current_utterance'],current_only=kwargs.get('current_only'),
            diagnostics=[x.model_dump(mode='json') for x in result.diagnostics],state=result.context.state_context.model_dump(mode='json')))
        persist();return result
    bridge.Lv4ContextBridge.build=build
    service=read.list_body_state_events
    def listed(*args,**kwargs):
        rows=service(*args,**kwargs)
        TRACE.append(dict(stage='body_list',rows=[dict(id=str(x.id),fatigue=x.fatigue,created_at=x.created_at,updated_at=x.updated_at) for x in rows]))
        persist();return rows
    read.list_body_state_events=listed
    body=read.read_body_source
    def source(*args,**kwargs):
        try:value=body(*args,**kwargs)
        except Exception as error:
            TRACE.append(dict(stage='body_origin',error=type(error).__name__,reason=str(error) if isinstance(error,PermissionError) else None));persist();raise
        TRACE.append(dict(stage='body_origin',status='verified'));persist();return value
    read.read_body_source=source
