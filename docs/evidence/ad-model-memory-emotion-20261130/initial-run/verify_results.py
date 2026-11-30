"""Artifact consistency and pure product decoder checks, NOT intelligence PASS."""
import ast,hashlib,json,os,sys,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parent
REPO=Path('C:/Users/qmzx3/noie-worktrees/ad-integration-20261130')
RUN=ROOT/'diagnostic-resume-1'
os.environ.update(DATABASE_URL='',PYTHON_DOTENV_DISABLED='1',OPENAI_API_KEY='synthetic-not-used')
def guard(event,args):
    if event in ('socket.connect','socket.getaddrinfo','socket.bind','sqlite3.connect','subprocess.Popen'):raise PermissionError('OFFLINE_CHECK_ONLY')
    if event=='open' and isinstance(args[0],(str,bytes)) and Path(os.fsdecode(args[0])).name.startswith('.env'):raise PermissionError('NO_ENV_FILE')
sys.addaudithook(guard)
sys.path.insert(0,str(REPO/'backend'))
import dotenv
dotenv.load_dotenv=lambda *a,**k:False
import agent.orchestrator
import memory_retriever as memory
import openai_analyzer as emotion
from memory_schemas import MemoryRetrievalCandidate
def read(path):return json.loads(path.read_text(encoding='utf8'))
results=read(RUN/'RESULTS.json');previous=read(REPO/'docs/evidence/ad-integration-20261130/COMPONENT_RESULTS.json')
original=read(REPO/'docs/evidence/ad-integration-20261130/COMPONENT_FREEZE.json')
class Checks(unittest.TestCase):
    def test_original_memory_payload_unchanged(self):
        before=previous['results'][0]['calls'][0]['request']
        after=results['calls'][1]['request']
        self.assertEqual(before,after)
        self.assertEqual(json.loads(after['input'][1]['content'])['current_user_input'],original['query'])
    def test_original_failed_semantic_assertion_still_fails(self):
        row=next(r for r in results['results'] if r['id']=='MR01')
        self.assertEqual(row['status'],'FAIL')
        self.assertIn(original['candidates'][3]['memory_id'],[r['memory_id'] for r in row['resolved']])
    def test_new_comparison_pass_not_counted_as_fix(self):
        row=next(r for r in results['results'] if r['id']=='MR02')
        self.assertEqual(row['status'],'PASS')
        self.assertEqual([r['memory_id'] for r in row['resolved']],[original['candidates'][4]['memory_id']])
    def test_real_output_parser_preserves_model_selection(self):
        candidates=[MemoryRetrievalCandidate.model_validate(row) for row in original['candidates']]
        for row in results['results']:
            if row['id'] not in ('MR01','MR02'):continue
            raw=json.loads(results['calls'][row['calls'][0]]['output'])['selected_memories']
            actual=memory.resolve_selected_memories(raw,candidates)
            self.assertEqual([r.model_dump(mode='json') for r in actual],row['resolved'])
    def test_emotion_internal_result_is_plain_typed_dict(self):
        sample={'primary_axis':{'like':.6,'dislike':.2},'emotion_axis':{a:.1 for a in 'FADJCGTR'},'state_summary':'합성 decoder 검사'}
        self.assertIsInstance(emotion.normalize_result(sample),dict)
        # The corrected runner must not call a Pydantic method on this TypedDict.
        text=(RUN/'worker.py').read_text(encoding='utf8')
        self.assertNotIn('value.model_dump',text);self.assertNotIn('checked.model_dump',text)
    def test_schema_not_cause_of_prompt_token_overrun(self):
        data=read(RUN/'TOKEN_ACCOUNTING.json')
        for row in data['routing_capacity_probes']:
            self.assertEqual(row['http'],400)
            self.assertEqual(row['body']['error']['n_prompt_tokens'],9677)
        self.assertEqual(data['routing']['output_reserved'],8192)
    def test_model_processes_cleaned_up(self):
        for root in (ROOT,RUN):
            record=read(root/'RUNTIME_PROCESS.json')
            self.assertTrue(record['server_exited']);self.assertTrue(record['worker_exited'])
    def test_script_ast(self):
        for root in (ROOT,RUN):
            for file in root.glob('*.py'):ast.parse(file.read_text(encoding='utf-8-sig'))
with (ROOT/'OFFLINE_CHECKS.txt').open('w',encoding='utf8') as out:
    result=unittest.TextTestRunner(stream=out,verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Checks))
(ROOT/'OFFLINE_CHECKS.json').write_text(json.dumps({'tests':result.testsRun,'failures':len(result.failures),'errors':len(result.errors),
    'scope':'artifact consistency and pure decoder only; no intelligence, network, DB or fresh model calls'}),encoding='utf8')
print(result.testsRun,len(result.failures),len(result.errors));sys.exit(not result.wasSuccessful())
