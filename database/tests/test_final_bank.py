import copy,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from build_final_bank import content_hash,split_records,projection,validate_projection
from import_official import ROOT


def fixture():
    options=[{'ordinal':1,'body':'Fixture A','is_correct':True},{'ordinal':2,'body':'Fixture B','is_correct':False}]
    return {'source_key':'99:1','topic_code':'99','body':'Fixture question','options':options,
            'correct_ordinal':1,'status':'confirmed','answer_source_page':1,'reviewed_at':'2026-11-12T00:00:00+00:00',
            'source_pages':[1],'content_sha256':content_hash('Fixture question',options),
            'images':[],'categories_status':'not_reviewed','categories':[]}


class FinalBankTests(unittest.TestCase):
    def test_pending_answer_stays_null_and_outside_confirmed_partition(self):
        q=fixture();q['status']='needs_review';q['correct_ordinal']=None
        for o in q['options']:o['is_correct']=None
        confirmed,pending=split_records([q]);self.assertEqual(confirmed,[]);self.assertEqual(pending,[q])
        with self.assertRaisesRegex(ValueError,'Never project'):projection([q],[],{},[])
    def test_pending_cannot_hide_guessed_answer(self):
        q=fixture();q['status']='needs_review'
        with self.assertRaisesRegex(ValueError,'unknown'):split_records([q])
    def test_duplicate_source_key_rejected(self):
        q=fixture()
        with self.assertRaisesRegex(ValueError,'Duplicate'):split_records([q,copy.deepcopy(q)])
    def test_exactly_one_correct_option_required(self):
        q=fixture();q['options'][1]['is_correct']=True
        with self.assertRaisesRegex(ValueError,'Exactly one'):split_records([q])

    def test_correct_flag_cannot_disagree_with_confirmed_ordinal(self):
        q=fixture();q['correct_ordinal']=2
        with self.assertRaisesRegex(ValueError,'match the confirmed ordinal'):split_records([q])
    def make_projection(self):
        release={'edition':'fixture','source_url':'https://example.invalid','order_date':'2025-10-29','order_number':'225',
                 'rights_status':'unclear','reviewer':'fixture','reviewed_at':'2026-11-12T00:00:00+00:00'}
        return projection([fixture()],[{'code':'99','title':'Fixture topic'}],release,[])
    def test_projection_matches_actual_schema_without_database_connection(self):
        result=validate_projection(self.make_projection(),ROOT/'database/migrations/001_initial.sql')
        self.assertTrue(result['offline_constraints_passed']);self.assertFalse(result['postgresql_executed'])
    def test_projection_cannot_link_question_to_other_release(self):
        p=self.make_projection();p['tables']['topic'][0]['release_id']=2
        second=copy.deepcopy(p['tables']['bank_release'][0]);second['id']=2;second['edition']='fixture-second'
        p['tables']['bank_release'].append(second)
        with self.assertRaisesRegex(ValueError,'Cross-release'):validate_projection(p,ROOT/'database/migrations/001_initial.sql')
    def test_projection_refuses_undeclared_database_column(self):
        p=self.make_projection();p['tables']['question'][0]['status']='confirmed'
        with self.assertRaisesRegex(ValueError,'Unexpected columns'):validate_projection(p,ROOT/'database/migrations/001_initial.sql')

    def test_numbering_rasters_are_preserved_outside_question_illustrations(self):
        q=fixture();q['images']=[{'path':'fixture-label','sha256':'a'*64,'source_page':1,'role':'source_option_label'},
                                {'path':'fixture-figure','sha256':'b'*64,'source_page':1,'role':'illustration'}]
        release=self.make_projection()['tables']['bank_release'][0]
        p=projection([q],[{'code':'99','title':'Fixture topic'}],release,[])
        self.assertEqual(len(p['tables']['question_media']),1)
        self.assertEqual(p['tables']['media_asset'][0]['local_path'],'fixture-figure')
        self.assertEqual(len(q['images']),2)


if __name__=='__main__':unittest.main()
