"""Secondary review guards; transactions never replace the bank or user data."""
import json,os,sys,unittest
from copy import deepcopy
from pathlib import Path

@unittest.skipUnless(os.environ.get('PDR_RUN_DB_TESTS')=='1','Requires explicit local PostgreSQL opt-in')
class CandidateReviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0,str(Path.cwd()/'database/scripts'))
        from local_postgres import ProjectPostgres
        from backend.tests.test_database_api import bank_snapshot
        cls.db=ProjectPostgres().connect();cls.before=bank_snapshot(cls.db)
    @classmethod
    def tearDownClass(cls):
        from backend.tests.test_database_api import bank_snapshot
        try:assert cls.before==bank_snapshot(cls.db),'Editorial test changed published data'
        finally:cls.db.close()
    def bundle(self):
        from backend.app.explanations import question_snapshot
        rev=self.db.execute('SELECT * FROM regulation_revision WHERE is_current').fetchone()
        old=self.db.execute("SELECT * FROM question_rule_review WHERE revision_id=%s AND status='candidate' AND evidence ? 'secondary_review' ORDER BY question_id LIMIT 1",(rev['id'],)).fetchone()
        self.assertIsNotNone(old,'Requires a persisted secondary-review candidate')
        q=question_snapshot(self.db,old['question_id']);e=old['evidence']
        links=self.db.execute('''SELECT b.locator,m.block_sha256,m.application_text,m.review_status status
            FROM regulation_question m JOIN regulation_block b ON b.id=m.block_id
            WHERE m.question_id=%s AND m.revision_id=%s ORDER BY priority''',(q['id'],rev['id'])).fetchall()
        row={**q,'status':'candidate','rationale':old['rationale'],'reviewer':e['reviewer'],
            'content_reviewed':True,'images_reviewed':e['images_reviewed'],'secondary_review':e['secondary_review'],'links':links}
        return {'format':'pdr-question-rules/1','revision_id':rev['id'],'revision_sha256':rev['source_sha256'],'records':[row]}
    def test_explicit_review_flag_and_truthful_codex_provenance_are_required(self):
        from question_rule_batches import publish
        bundle=self.bundle();self.db.execute('SET default_transaction_read_only=off')
        with self.db.transaction(force_rollback=True),self.assertRaises(ValueError):publish(self.db,bundle)
        altered=deepcopy(bundle);altered['records'][0]['secondary_review']['independent_expert_review']=True
        with self.db.transaction(force_rollback=True),self.assertRaises(ValueError):publish(self.db,altered,True)
    def test_wrong_edition_and_incomplete_option_review_are_rejected(self):
        from question_rule_batches import publish
        self.db.execute('SET default_transaction_read_only=off')
        for patch in ({'edition_date':'2000-01-01'},{'question_and_all_options_read':False}):
            altered=self.bundle();altered['records'][0]['secondary_review'].update(patch)
            with self.subTest(patch=patch),self.db.transaction(force_rollback=True),self.assertRaises(ValueError):publish(self.db,altered,True)
    def test_failed_second_record_rolls_back_the_first_review_update(self):
        from question_rule_batches import publish
        from question_rule_backup import digest
        bundle=self.bundle();qid=bundle['records'][0]['id']
        def state():
            return digest(self.db.execute('SELECT * FROM question_rule_review WHERE question_id=%s',(qid,)).fetchall()),digest(self.db.execute('SELECT * FROM regulation_question WHERE question_id=%s',(qid,)).fetchall())
        before=state();bundle['records'][0]['rationale']+=' Synthetic test-only rollback marker.'
        invalid=deepcopy(bundle['records'][0]);invalid['sha256']='0'*64;bundle['records'].append(invalid)
        self.db.execute('SET default_transaction_read_only=off')
        with self.assertRaises(ValueError),self.db.transaction():publish(self.db,bundle,True)
        self.assertEqual(state(),before)

    def test_referential_quotations_keep_their_full_antecedents(self):
        from question_rule_context import enclosing_headings
        rows=self.db.execute('''SELECT b.*,s.number section_number FROM regulation_block b
            JOIN regulation_section s ON s.id=b.section_id WHERE b.revision_id=(SELECT id FROM regulation_revision WHERE is_current)''').fetchall()
        byloc={r['locator']:r for r in rows}
        for child,parent in [('n620','n619'),('n623','n622'),('n625','n624'),('n642','n641')]:
            self.assertIn(parent,[r['locator'] for r in enclosing_headings(byloc[child],rows)])
        groups={}
        for r in self.db.execute('''SELECT m.question_id,b.locator FROM regulation_question m
            JOIN regulation_block b ON b.id=m.block_id WHERE m.review_status='verified' '''):
            groups.setdefault(r['question_id'],set()).add(r['locator'])
        for qid,locators in groups.items():
            for child,parent in [('n620','n619'),('n623','n622'),('n625','n624'),('n642','n641')]:
                if child in locators:self.assertIn(parent,locators,(qid,child,parent))
