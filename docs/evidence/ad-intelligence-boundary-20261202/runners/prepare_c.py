"""Capture the actual modified adapter request; no API or database access."""
import json,os,sys
from pathlib import Path
from types import SimpleNamespace
H=Path(__file__).resolve().parent
R=Path('C:/Users/qmzx3/noie-worktrees/ad-integration-20261130')
sys.path[:0]=[str(Path('C:/Users/qmzx3/AppData/Local/Temp/noie-ad-core-four-20261202-1/deps')),str(R/'backend')]
os.environ.update(DATABASE_URL='',OPENAI_API_KEY='',PYTHON_DOTENV_DISABLED='1',OPENAI_MODEL='gpt-6-luna',OPENAI_AGENT_MODEL='gpt-6-luna',NOIE_MODEL_TRANSPORT='responses')
from agent.lv4.recommendation_adapter import OpenAIRecommendationAdapter,ORCHESTRATOR_SYSTEM_PROMPT,activity_system_prompt
from agent.lv4.recommendation_context import RecommendationContext
from agent.lv4.schemas import OpinionEvidence
plan=json.loads((H/'AB_PLAN.json').read_text(encoding='utf8'))
old=plan['requests']['B'];payload=json.loads(old['input'][-1]['content'])
captured=[]
output=json.loads((H/'AB_RESULTS.json').read_text(encoding='utf8'))['outputs']['B']['output']
class Client:
    def __init__(self):self.responses=self
    def create(self,**kw):captured.append(kw);return SimpleNamespace(output_text=output,status='completed')
context=RecommendationContext(current_utterance=payload['current_user_utterance'],reference_time=payload['reference_time'])
decision=OpenAIRecommendationAdapter(Client())(context,[OpinionEvidence.model_validate(e) for e in payload['recommendation_evidence']])
new=dict(captured[0],store=False,service_tier='default')
assert new['input'][1:]==old['input'][1:]
assert new['text']==old['text'] and new['reasoning']==old['reasoning'] and new['max_output_tokens']==old['max_output_tokens']
assert old['input'][0]['content'].startswith(ORCHESTRATOR_SYSTEM_PROMPT)
assert new['input'][0]['content']==activity_system_prompt()+old['input'][0]['content'][len(ORCHESTRATOR_SYSTEM_PROMPT):]
assert decision.joint is not None
(H/'C_REQUEST.json').write_text(json.dumps(new,ensure_ascii=False,indent=2),encoding='utf8')
(H/'INPUT_COMPARISON.json').write_text(json.dumps(dict(B_system_chars=len(old['input'][0]['content']),C_system_chars=len(new['input'][0]['content']),
    exact_payload=True,exact_schema=True,exact_purpose_suffix=True,exact_model_reasoning_output=True,
    change='Only the shared base role/domain routing prefix; original Recommendation policy retained verbatim. No new correct answer.'),indent=2),encoding='utf8')
print('Captured current adapter C; only base-role prefix differs.')
