"""All writes are rolled back in the explicitly named disposable database."""
import copy,json,os,sys,unittest
from unittest.mock import patch
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'database/scripts'));sys.path.insert(0,str(ROOT))
from remaining_review_isolated import connect,DATABASE
from import_remaining_explanations import OUT,DATA,CONTENT,plan,apply,write,text_sha,canonical,sha
from backend.app.explanations import ExplanationStore

@unittest.skipUnless(os.environ.get('PDR_RUN_REMAINING_REVIEW_TESTS')=='1','Requires disposable remaining-review database')
class RemainingImportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db=connect();assert cls.db.info.dbname==DATABASE
        cls.db.execute('SET default_transaction_read_only=off')
        cls.export=OUT/'synthetic-all-approved.json'
    @classmethod
    def tearDownClass(cls):cls.db.close()
    def changed_export(self,change):
        raw=json.loads(self.export.read_text(encoding='utf8'));change(raw['payload'])
        raw['sha256']=text_sha(canonical(raw['payload']))
        path=OUT/'test-synthetic-changed.json';write(path,raw);return path
    def test_all_94_approved_exact_and_repeat_is_idempotent(self):
        bundle=plan(self.db,self.export);self.assertEqual(bundle['ready'],94);self.assertFalse(bundle['held'])
        with self.db.transaction(force_rollback=True):
            apply(self.db,bundle,self.export)
            result=apply(self.db,plan(self.db,self.export),self.export)
            self.assertEqual(result['counts'],{'unchanged':94});self.assertTrue(result['protected_374_unchanged'])
        store=object.__new__(ExplanationStore);store.authorize=lambda *args:None
        for r in bundle['records']:
            self.assertEqual(store._read(self.db,None,None,r['question_id'])['external']['explanation_text'],r['explanation_text'])
    def test_editorial_approval_cannot_publish_unknown_changed_factual_claim(self):
        path=self.changed_export(lambda p:p['decisions'][0].update(final_explanation='Розворот на будь-якому мосту дозволений.'))
        bundle=plan(self.db,path);self.assertEqual(bundle['ready'],93)
        self.assertIn('changed_text_requires_content_review',bundle['held'][0]['reasons'])
    def test_unreviewed_and_rejected_decisions_never_publish(self):
        path=self.changed_export(lambda p:[d.update(status='rework' if i%2 else 'unreviewed') for i,d in enumerate(p['decisions'])])
        bundle=plan(self.db,path);self.assertEqual(bundle['ready'],0);self.assertEqual(bundle['not_approved'],94)
    def test_changed_question_key_invalidates_approval_without_changing_bank(self):
        qid=json.loads(DATA.read_text(encoding='utf8'))['questions'][0]['id']
        from backend.app.explanations import question_snapshot
        def changed(c,identity):
            snapshot=question_snapshot(c,identity)
            if identity==qid:snapshot['sha256']='0'*64
            return snapshot
        # Simulate a different bank revision at the read boundary; the immutable
        # source bank itself is not edited, even in the disposable database.
        with patch('import_remaining_explanations.question_snapshot',changed):
            b=plan(self.db,self.export)
            self.assertTrue(any('question_changed' in r['reasons'] for r in b['held']))
    def test_changed_source_manifest_is_rejected(self):
        # Mutate a detached plan, not the reviewed source files.
        bundle=copy.deepcopy(plan(self.db,self.export));bundle['content_manifest_sha256']='0'*64
        with self.db.transaction(force_rollback=True):
            with self.assertRaises(AssertionError):apply(self.db,bundle,self.export)
    def test_concurrent_text_is_not_silently_overwritten(self):
        bundle=plan(self.db,self.export);qid=bundle['records'][0]['question_id']
        with self.db.transaction(force_rollback=True):
            # Use a valid non-published status; the previous-row compare must catch it.
            self.db.execute("UPDATE question_explanation SET review_status='candidate',explanation_text='Concurrent editor text' WHERE question_id=%s",(qid,))
            with self.assertRaisesRegex(AssertionError,'Concurrent'):apply(self.db,bundle,self.export)
    def owner_authorized_export(self):
        path=OUT/'test-synthetic-owner-authorized.json';raw=json.loads(self.export.read_text(encoding='utf8'));write(path,raw)
        approval={'format':'pdr-explicit-owner-approval/1','origin':'explicit_owner_instruction',
            'decision_file_sha256':sha(path),'dataset_sha256':sha(DATA),'content_manifest_sha256':sha(CONTENT),
            'approved_texts':{str(d['question_id']):text_sha(d['final_explanation']) for d in raw['payload']['decisions']}}
        write(path.with_suffix('.authorization.json'),approval)
        return path,approval
    def test_owner_instruction_is_preserved_without_claiming_manual_clicks(self):
        path,_=self.owner_authorized_export();bundle=plan(self.db,path)
        self.assertEqual(bundle['ready'],94)
        for r in bundle['records']:
            self.assertEqual(r['reviewed_by'],'owner:explicit-instruction')
            self.assertEqual(r['evidence']['approval_origin'],'explicit_owner_instruction')
            self.assertEqual(r['evidence']['authorization_sha256'],sha(path.with_suffix('.authorization.json')))
    def test_owner_instruction_cannot_approve_a_different_text(self):
        path,approval=self.owner_authorized_export();key=next(iter(approval['approved_texts']))
        approval['approved_texts'][key]='0'*64;write(path.with_suffix('.authorization.json'),approval)
        with self.assertRaises(AssertionError):plan(self.db,path)

if __name__=='__main__':unittest.main()
