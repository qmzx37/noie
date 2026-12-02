"""Observe deterministic review stages; no new model role or authority."""
def install(out,stack):
    from unittest.mock import patch
    from agent.lv4.critic_specialist import CriticSpecialist
    from agent.lv4.arbitrator_specialist import ArbitratorSpecialist
    for name,cls in (('critic',CriticSpecialist),('arbitrator',ArbitratorSpecialist)):
        run=cls._run
        def reviewed(self,request,_run=run,_name=name):
            value=_run(self,request)
            out.setdefault('review_stages',[]).append(dict(stage=_name,input=request.model_dump(mode='json'),
                output=value.model_dump(mode='json'),execution='existing deterministic Specialist, NOT independent LLM inference'))
            return value
        stack.enter_context(patch.object(cls,'_run',reviewed))
