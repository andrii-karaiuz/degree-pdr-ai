"""Opaque fixture text only; no third-party ranking is embedded here."""
import copy,hashlib,sys,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from match_authorized_list import ROOT,match_records,validate_permission


class AuthorizedMatcherTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(dir=ROOT/'database/generated',prefix='authorized-match-test-');self.addCleanup(self.tmp.cleanup)
        evidence=Path(self.tmp.name)/'synthetic-permission.txt';evidence.write_text('SYNTHETIC UNIT TEST ONLY',encoding='utf-8')
        self.permission={'status':'granted','covers_ranking_selection':True,'source_url':'https://example.invalid/fixture',
            'rights_holder':'SYNTHETIC FIXTURE','permission_reference':'UNIT TEST ONLY','reviewer':'UNIT TEST','reviewed_at':'2020-01-01T00:00:00+00:00',
            'allowed_uses':['match','redistribute_ranking'],'evidence':{'path':evidence.relative_to(ROOT).as_posix(),'sha256':hashlib.sha256(evidence.read_bytes()).hexdigest()}}
        self.q={'source_key':'99:1','body':'TOKEN BODY 30?','options':[{'ordinal':1,'body':'TOKEN A'},{'ordinal':2,'body':'TOKEN B'}],'correct_ordinal':2}
        self.e={**copy.deepcopy(self.q),'external_id':'fixture-1','section_code':'99','correct_ordinal':1}
    def match(self,bank=None,external=None):return match_records(bank or [self.q],external or [self.e],self.permission)
    def test_exact_matching_ignores_external_answers_and_never_activates(self):
        result=self.match();self.assertEqual(result['matched'],1);self.assertEqual(result['records'][0]['source_key'],'99:1')
        self.assertFalse(result['activated']);self.assertFalse(result['answer_fields_imported']);self.assertNotIn('correct_ordinal',str(result));self.assertEqual(self.q['correct_ordinal'],2)
    def test_whitespace_case_and_apostrophe_normalization(self):
        self.e['body']='  token\nbody 30? ';self.e['options'][0]['body']=' token  a ';self.assertEqual(self.match()['matched'],1)
    def test_changed_text_numbers_sections_and_option_order_require_review(self):
        for key,value in [('body','TOKEN BODY 31?'),('section_code','98'),('options',[{'ordinal':1,'body':'TOKEN B'},{'ordinal':2,'body':'TOKEN A'}]),('options',[{'ordinal':2,'body':'TOKEN A'},{'ordinal':1,'body':'TOKEN B'}])]:
            entry={**self.e,key:value};result=self.match(external=[entry]);self.assertEqual(result['needs_review'],1);self.assertIsNone(result['records'][0]['source_key'])
    def test_duplicate_official_content_and_duplicate_targets_are_not_silently_chosen(self):
        result=self.match(bank=[self.q,{**self.q,'source_key':'99:2'}]);self.assertEqual(result['records'][0]['reason'],'ambiguous_official_duplicates')
        result=self.match(external=[self.e,{**self.e,'external_id':'fixture-2'}]);self.assertEqual(result['needs_review'],2)
        result=self.match(external=[self.e,self.e]);self.assertEqual(result['needs_review'],2)
    def test_missing_changed_expired_or_insufficient_permission_is_rejected(self):
        for change in [{'status':'unknown'},{'covers_ranking_selection':False},{'allowed_uses':['match']},{'expires_at':'2021-01-01T00:00:00+00:00'}, {'evidence':{'path':'README.md','sha256':'x'}}]:
            with self.subTest(change=change),self.assertRaises(ValueError):validate_permission({**self.permission,**change})
        Path(ROOT/self.permission['evidence']['path']).write_text('CHANGED',encoding='utf-8')
        with self.assertRaises(ValueError):self.match()
