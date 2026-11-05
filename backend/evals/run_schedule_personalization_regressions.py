"""Changed-boundary SQLite/ASGI/SDK Mock regressions, never a live API evaluation."""
from pathlib import Path
import json,sys,unittest
sys.path.insert(0,str(Path(__file__).resolve().parent))
import run_schedule_completion_guard_tests as guard
import run_schedule_semantic_tests as sdk

class Integrated(guard.Cases):
    def test_I01_current_H1_completion(self):self.test_T01_new_completion()
    def test_I02_preserved_legacy_block_and_explicit_recovery(self):self.test_T30_blocked_legacy_then_authorized_failure_cleanup_and_Recovery()
    def test_I03_SQL_receipt_failure(self):self.test_T12_actual_receipt_SQL_failure()
    def test_I04_Assistant_failure_repeated_recovery(self):self.test_T02_Assistant_failure_and_repeated_Recovery()
    def test_I05_late_Source_change(self):self.test_T29_Source_change_after_previous_final_check()
    def test_I06_stale_Revision(self):self.test_T04_Source_revision_changed()
    def test_I07_H1_foreign_Source(self):self.test_T14_foreign_Source()
    def test_I08_old_Reader_rejects(self):self.test_T13_old_Reader()
    def test_I09_existing_CRUD(self):self.test_02_api_detail_list_update_cancel()
    def test_I10_Preview_and_explicit_approval(self):self.test_G01_existing_create_Preview_and_completion()
    def test_I11_unsupported_mixed_H1(self):self.test_H03_owner_revision_and_mixed_sources_rejected()
    def test_I12_cancelled_occurrence_H1_stale(self):self.test_T09_recurrence_exception()

class ModelBoundary(sdk.Cases):
    def test_U01_HTTP_failure_is_UNAVAILABLE_not_clarification(self):
        before=self.domain()
        with self.model({},http_status=429) as ctor:flow=self.start_flow(sdk.CREATE)
        self.assertEqual(flow['status'],'UNAVAILABLE');self.assertEqual(len(self.sdk),1);self.assertEqual(ctor.call_count,1)
        self.assertEqual(self.domain(),before)
    def test_U02_valid_clarification(self):self.test_S09_model_clarification_and_unresolved_conditions()
    def test_U03_default_off_and_personal_profile_not_supplied(self):self.test_S14_default_off_and_unsupported_personal_profile()
    def test_U04_current_only_Preview_then_approval(self):self.test_S01_SDK_create_preview_then_explicit_approval()

if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser();parser.add_argument('--result',required=True);args=parser.parse_args()
    suite=unittest.TestSuite([*(Integrated(name) for name in sorted(vars(Integrated)) if name.startswith('test_I')),
        *(ModelBoundary(name) for name in sorted(vars(ModelBoundary)) if name.startswith('test_U'))])
    result=unittest.TextTestRunner(verbosity=2).run(suite)
    summary={'tests':result.testsRun,'PASS':result.testsRun-len(result.failures)-len(result.errors),'FAIL':len(result.failures),
        'ERROR':len(result.errors),'actual_API_calls':0,'Native_PostgreSQL':'NOT_RUN',
        'sdk_transport':'MOCK_ONLY','old_S13_preserved':'NEW_U01_EXPECTS_UNAVAILABLE_NO_OLD_EXPECTATION_EDIT'}
    Path(args.result).write_text(json.dumps(summary,indent=2)+'\n',encoding='ascii')
    print(json.dumps(summary));raise SystemExit(0 if result.wasSuccessful() else 1)
