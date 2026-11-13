"""Technical fixtures for external evidence; no official question material."""
import copy,json,sys,unittest
from html import escape
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import test_bank_adapter as adapter_fixtures
from external_answers import EXTERNAL_STATUS,parse_question_page,verify_external_confirmation,build_external_bank,plain_options
from bank_adapter import Context,prepare_bank,readiness_report
from import_official import sha


class ExternalEvidenceTests(unittest.TestCase):
    # Reuse setup/cleanup only; do not duplicate inherited adapter tests.
    setUp=adapter_fixtures.AdapterTests.setUp
    tearDown=adapter_fixtures.AdapterTests.tearDown
    relative=None
    write_source=adapter_fixtures.AdapterTests.write_source
    validate=adapter_fixtures.AdapterTests.validate
    codes=adapter_fixtures.AdapterTests.codes
    bundle=adapter_fixtures.AdapterTests.bundle

    def external(self,legal=False):
        q=self.q;old=copy.deepcopy(q);old.update(status='needs_review',correct_ordinal=None,answer_evidence=None,answer_source_page=None)
        for o in old['options']:o['is_correct']=None
        base=self.path/'base.json';base.write_text(json.dumps({'records':[old]}),encoding='utf-8')
        proof={'format':'degree-pdr-external-confirmation/1','source_key':q['source_key'],'correct_ordinal':1,
               'body':q['body'],'options':plain_options(q),'content_sha256':q['content_sha256'],
               'source_json_sha256':q['source_json_sha256'],'reviewed_at':q['reviewed_at'],'reviewer':'Synthetic fixture review',
               'base_bank':{'path':self.relative(base),'sha256':sha(base)},'official_key_2025_verified':False}
        if legal:
            source=self.path/'legal.json';source.write_text(json.dumps({'url':'https://example.invalid/law','paragraph':'Synthetic legal rule fixture',
                'contains_exam_question_and_numbered_options':False,'official_answer_key_2025_verified':False}),encoding='utf-8')
            proof.update(basis='legislation_support_for_local_option',support_excerpt='Synthetic legal rule fixture',
                         semantic_review_completed=True,semantic_review_note='Explicit synthetic semantic review, not a literal option list.',
                         comparison={'question_text':'not_present_in_legislation','all_options_in_order':'not_present_in_legislation',
                                     'answer':'explicit_semantic_review_of_legal_rule'})
            proof['source']={'path':self.relative(source),'sha256':sha(source),'url':'https://example.invalid/law'}
        else:
            source=self.path/'external.html'
            html='<section data-question-id="fixture-42" data-correct-variant="1"><h1 class="test2-question-text">'+escape(q['body'])+'</h1>'
            for o in q['options']:
                html+=f'<button class="test2-answer-btn" data-id="fixture-42" data-v="{o["ordinal"]}"><span class="marker">{o["ordinal"]}</span><span class="test2-answer-text">'+escape(o['body'])+'</span></button>'
            html+='<div class="test-help-correct-answer"><strong>Synthetic correct answer:</strong>'+escape(q['options'][0]['body'])+'</div></section>'
            source.write_text(html,encoding='utf-8')
            proof.update(basis='third_party_question_and_answer_match',comparison={'question_text':'matched','all_options_in_order':'matched','answer':'explicitly_declared_by_external_site'})
            proof['source']={'path':self.relative(source),'sha256':sha(source),'url':'https://example.invalid/question','external_question_id':'fixture-42'}
        self.proof=proof;self.proof_path=self.path/'proof.json';self.cached_source=source
        q.update(status=EXTERNAL_STATUS,answer_source_page=None,official_key_review_status='needs_review',official_key_correct_ordinal=None)
        self.save_proof()
        return q
    def save_proof(self):
        self.proof_path.write_text(json.dumps(self.proof),encoding='utf-8')
        self.ref={'path':self.relative(self.proof_path),'sha256':sha(self.proof_path)}
        self.q['answer_evidence']={'method':'external_source_confirmation','external_confirmation':self.ref,'official_key_2025_verified':False}
    def test_exact_external_match_remains_inactive(self):
        self.external();r=self.validate()
        self.assertEqual(r['verification']['answer']['review'],'verified_external')
        self.assertFalse(r['ready_for_use']);self.assertEqual(r['verification']['answer']['automatic'],'passed')
    def test_legal_support_does_not_claim_a_numbered_external_question(self):
        self.external(legal=True);r=self.validate()
        self.assertEqual(r['verification']['answer']['review'],'verified_external');self.assertFalse(r['ready_for_use'])
    def test_legal_support_cannot_claim_literal_option_order_match(self):
        self.external(legal=True);self.proof['comparison']['all_options_in_order']='matched';self.save_proof()
        self.assertIn('external_evidence_invalid',self.codes(self.validate(),'answer'))
    def test_external_proof_cannot_claim_official_key_read(self):
        self.external();self.proof['official_key_2025_verified']=True;self.save_proof()
        self.assertIn('external_evidence_invalid',self.codes(self.validate(),'answer'))
    def test_changed_local_option_order_invalidates_proof(self):
        self.external();self.q['options'][0]['body'],self.q['options'][1]['body']=self.q['options'][1]['body'],self.q['options'][0]['body']
        self.assertIn('external_evidence_invalid',self.codes(self.validate(),'answer'))
    def test_changed_cached_answer_rejected_even_after_source_hash_update(self):
        self.external();self.cached_source.write_text(self.cached_source.read_text().replace('data-correct-variant="1"','data-correct-variant="2"'))
        self.proof['source']['sha256']=sha(self.cached_source);self.save_proof()
        self.assertIn('external_evidence_invalid',self.codes(self.validate(),'answer'))
    def test_changed_proof_hash(self):
        self.external();self.proof_path.write_text('{}')
        self.assertIn('external_evidence_invalid',self.codes(self.validate(),'answer'))
    def test_external_answer_cannot_receive_an_official_key_page(self):
        self.external();self.q['answer_source_page']=1
        self.assertIn('external_evidence_invalid',self.codes(self.validate(),'answer'))
    def test_correct_flags_still_have_to_agree(self):
        self.external();self.q['options'][1]['is_correct']=True
        self.assertIn('external_evidence_invalid',self.codes(self.validate(),'answer'))
    def test_format_2_requires_exact_external_partition(self):
        self.external();path,_=self.bundle()
        bank=json.loads(path.read_text());bank['format']='degree-pdr-bank/2';path.write_text(json.dumps(bank))
        (self.path/'confirmed.json').write_text('{"records":[]}')
        (self.path/'external-confirmed.json').write_text(json.dumps({'records':[self.q]}))
        report=readiness_report(prepare_bank(path,1))
        self.assertEqual(report['answer_confirmed'],0);self.assertEqual(report['answer_external_confirmed'],1)
        self.assertEqual(report['answer_supported_total'],1);self.assertEqual(report['global_errors'],[])
        (self.path/'external-confirmed.json').write_text('{"records":[]}')
        self.assertTrue(prepare_bank(path,1)['global_errors'])
    def test_cannot_replace_previously_known_answer(self):
        path,_=self.bundle();decisions=self.path/'decisions.json'
        decisions.write_text(json.dumps({'reviewer':'Synthetic fixture','records':[{'source_key':self.q['source_key']}]}))
        with self.assertRaisesRegex(ValueError,'Never replace a known answer'):
            build_external_bank(path,decisions,self.path/'new-bank')
        self.assertFalse((self.path/'new-bank').exists())
    def test_duplicate_external_question_identity_rejected(self):
        html='<section data-question-id="a" data-correct-variant="1"></section><section data-question-id="b" data-correct-variant="1"></section>'
        with self.assertRaises(ValueError):parse_question_page(html)


if __name__=='__main__':unittest.main()
