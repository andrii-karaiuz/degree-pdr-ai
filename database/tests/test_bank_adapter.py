"""Synthetic technical fixtures only; never add official materials to Git."""
import copy,json,sys,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from PIL import Image
from bank_adapter import Context,validate_record,prepare_bank,readiness_report,fingerprint,source_fingerprint
from build_final_bank import content_hash
from import_official import LOCAL,ROOT,sha
from postgres_importer import validate_bundle,ImportConflict,refresh_bundle


class AdapterTests(unittest.TestCase):
    def setUp(self):
        LOCAL.mkdir(exist_ok=True)
        self.temp=tempfile.TemporaryDirectory(prefix='adapter-test-',dir=LOCAL)
        self.path=Path(self.temp.name).resolve()
        assert self.path.is_relative_to(LOCAL.resolve())
        def relative(p):return p.relative_to(ROOT).as_posix()
        self.relative=relative
        for name in ['questions','answers']:(self.path/(name+'.pdf')).write_bytes(b'synthetic document fixture')
        scan=self.path/'scan.png';Image.new('RGB',(10,10),'white').save(scan)
        self.docs={name:{'kind':name,'path':relative(self.path/(name+'.pdf')),'sha256':sha(self.path/(name+'.pdf')),'page_count':1,'url':'https://example.invalid/'+name} for name in ['questions','answers']}
        self.topics={'99':{'code':'99','title':'Synthetic test topic'}}
        options=[{'ordinal':1,'body':'Synthetic option A','is_correct':True},{'ordinal':2,'body':'Synthetic option B','is_correct':False}]
        self.raw={'source_key':'99:1','body':'Synthetic technical fixture?','source_pages':[1],
                  'options':copy.deepcopy(options),'reviewed':True,'correct_ordinal':1,
                  'source_blocks':[{'text':'Synthetic technical fixture? Synthetic option A Synthetic option B'}],
                  'images':[],'images_status':'reviewed','categories':[],'categories_status':'reviewed'}
        self.source=self.path/'source.json';self.write_source()
        self.q={'source_key':'99:1','topic_code':'99','question_number':1,'body':self.raw['body'],'source_pages':[1],
                'options':options,'correct_ordinal':1,'status':'confirmed','reviewed_at':'2026-11-12T00:00:00+00:00','answer_source_page':1,
                'answer_evidence':{'scan_path':relative(scan),'scan_sha256':sha(scan)},
                'source_json':relative(self.source),'source_json_sha256':sha(self.source),'images':[],
                'categories':[],'categories_status':'reviewed','question_text_review_status':'reviewed','images_visual_review_status':'reviewed',
                'content_sha256':content_hash(self.raw['body'],options)}
    def tearDown(self):
        assert self.path.is_relative_to(LOCAL.resolve())
        self.temp.cleanup()
    def write_source(self):self.source.write_text(json.dumps({'questions':[self.raw]}),encoding='utf-8')
    def validate(self,q=None):return validate_record(q or self.q,self.topics,self.docs,Context())
    def codes(self,row,part):return {i['code'] for i in row['verification'][part]['issues']}
    def bundle(self):
        bank={'format':'degree-pdr-bank/1','asset_path_base':'project_root','expected_question_count':1,
              'records':[self.q],'topics':list(self.topics.values()),'source_documents':list(self.docs.values()),
              'release':{'edition':'synthetic'}}
        p=self.path/'bank.json';p.write_text(json.dumps(bank),encoding='utf-8')
        (self.path/'confirmed.json').write_text(json.dumps({'records':[self.q]}),encoding='utf-8')
        (self.path/'needs-review.json').write_text(json.dumps({'records':[]}),encoding='utf-8')
        return p,prepare_bank(p,1)
    def test_explicit_source_reviews_are_preserved(self):self.assertTrue(self.validate()['ready_for_use'])
    def test_confirmed_answer_does_not_imply_text_review(self):
        self.q['question_text_review_status']='not_reviewed';r=self.validate()
        self.assertFalse(r['ready_for_use']);self.assertEqual(r['verification']['answer']['review'],'verified')
    def test_forged_canonical_flags_cannot_promote_unreviewed_source(self):
        self.raw.update(reviewed=False,categories_status='not_reviewed',images_status='not_reviewed');self.write_source()
        self.q['source_json_sha256']=sha(self.source);r=self.validate()
        for part in ['text','options','category','images']:self.assertEqual(r['verification'][part]['review'],'needs_review')
    def test_missing_text(self):
        self.q['body']=' ';self.assertIn('missing_question_text',self.codes(self.validate(),'text'))
    def test_numbering_gap(self):
        self.q['options'][1]['ordinal']=3;self.assertIn('non_contiguous_or_duplicate_options',self.codes(self.validate(),'options'))
    def test_duplicate_options(self):
        self.q['options'][1]['body']=self.q['options'][0]['body'];self.assertIn('duplicate_option_text',self.codes(self.validate(),'options'))
    def test_missing_option_body_does_not_abort_validation(self):
        self.q['options'][1]['body']=None;self.assertIn('empty_option_text',self.codes(self.validate(),'options'))
    def test_malformed_arrays_are_quarantined(self):
        for options in ['invalid',[None]]:
            q=copy.deepcopy(self.q);q['options']=options;self.assertFalse(self.validate(q)['ready_for_use'])
    def test_wrong_correct_ordinal(self):
        self.q['correct_ordinal']=4;self.assertIn('correct_answer_not_an_existing_option',self.codes(self.validate(),'answer'))
    def test_correct_flags_disagree(self):
        self.q['options'][1]['is_correct']=True;self.assertIn('correct_flags_disagree_with_ordinal',self.codes(self.validate(),'answer'))
    def test_forced_questions_never_become_active(self):
        for key in ['53:39','54:24']:
            q=copy.deepcopy(self.q);q['source_key']=key;r=self.validate(q)
            self.assertFalse(r['ready_for_use']);self.assertIn('unconfirmed_answer_must_be_null',self.codes(r,'answer'))
    def test_unknown_answer_remains_null(self):
        self.q.update(status='needs_review',correct_ordinal=None)
        for o in self.q['options']:o['is_correct']=None
        r=self.validate();self.assertEqual(r['verification']['answer']['automatic'],'pending');self.assertFalse(r['ready_for_use'])
    def test_bad_category(self):
        self.q['categories']=['Z'];self.assertIn('invalid_category_code',self.codes(self.validate(),'category'))
    def test_missing_image(self):
        self.q['images']=[{'path':self.relative(self.path/'missing.png'),'sha256':'a'*64,'source_page':1,'role':'illustration'}]
        self.assertIn('missing_or_corrupt_image',self.codes(self.validate(),'images'))
    def test_corrupt_image_with_matching_hash(self):
        p=self.path/'broken.png';p.write_bytes(b'invalid image')
        self.q['images']=[{'path':self.relative(p),'sha256':sha(p),'source_page':1,'role':'illustration'}]
        self.assertIn('missing_or_corrupt_image',self.codes(self.validate(),'images'))
    def test_changed_source_hash(self):
        self.source.write_text('{}');self.assertIn('source_evidence_invalid',self.codes(self.validate(),'text'))
    def test_changed_scan_hash(self):
        self.q['answer_evidence']['scan_sha256']='a'*64
        self.assertIn('answer_evidence_invalid',self.codes(self.validate(),'answer'))
    def test_legacy_answer_page_mismatch(self):
        self.q['answer_evidence']['details']={'source_page':2}
        self.assertIn('answer_evidence_invalid',self.codes(self.validate(),'answer'))
    def test_path_escape(self):
        with self.assertRaises(ValueError):Context().path('../outside.png')
    def test_source_page_mismatch(self):
        self.q['source_pages']=[2];self.assertIn('invalid_source_pages',self.codes(self.validate(),'text'))
    def test_source_text_change_caught(self):
        self.q['body']='Changed fixture';self.assertIn('question_text_not_matched_to_source',self.codes(self.validate(),'text'))
    def test_readiness_and_bundle_integrity(self):
        _,bundle=self.bundle();validate_bundle(bundle)
        r=readiness_report(bundle);self.assertEqual(r['fully_ready'],1);self.assertEqual(r['global_errors'],[])
        bundle['records'][0]['ready_for_use']=False
        with self.assertRaisesRegex(ImportConflict,'checksum'):validate_bundle(bundle)
    def test_answer_unknown_to_known_does_not_change_source_identity(self):
        old=source_fingerprint(self.q);self.q['correct_ordinal']=2;self.assertEqual(source_fingerprint(self.q),old)
        self.q['options'][0]['body']='Changed';self.assertNotEqual(source_fingerprint(self.q),old)
    def test_split_mismatch_blocks_entire_bundle(self):
        path,_=self.bundle();(self.path/'confirmed.json').write_text('{"records":[]}')
        b=prepare_bank(path,1);self.assertTrue(b['global_errors']);self.assertFalse(b['records'][0]['ready_for_use'])
    def test_fresh_validation_rejects_edited_review_checks(self):
        path,b=self.bundle();b.update(input_bank=self.relative(path),input_bank_sha256=sha(path))
        self.assertEqual(refresh_bundle(b)['bundle_sha256'],b['bundle_sha256'])
        b['records'][0]['verification']['text']['review_basis']='forged'
        b['bundle_sha256']=fingerprint({k:v for k,v in b.items() if k not in {'bundle_sha256','input_bank','input_bank_sha256'}})
        with self.assertRaisesRegex(ImportConflict,'validation results changed'):refresh_bundle(b)
    def test_source_coverage_catches_missing_last_question(self):
        path,_=self.bundle();extra=copy.deepcopy(self.raw);extra['source_key']='99:2'
        self.source.write_text(json.dumps({'questions':[self.raw,extra]}),encoding='utf-8')
        bank=json.loads(path.read_text());bank['records'][0]['source_json_sha256']=sha(self.source)
        path.write_text(json.dumps(bank),encoding='utf-8');(self.path/'confirmed.json').write_text(json.dumps({'records':bank['records']}),encoding='utf-8')
        b=prepare_bank(path,1);self.assertIn('canonical_source_coverage_mismatch',{e['code'] for e in b['global_errors']})


if __name__=='__main__':unittest.main()
