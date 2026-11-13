import json
from pathlib import Path
import sys,tempfile,threading,unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from review_tool import ReviewStore,valid_box,verified_label_options
from import_official import ROOT,sha


class ReviewerTests(unittest.TestCase):
    def setUp(self):
        from PIL import Image
        temporary_root=ROOT/'database/generated';temporary_root.mkdir(exist_ok=True)
        self.tmp=tempfile.TemporaryDirectory(dir=temporary_root);self.addCleanup(self.tmp.cleanup)
        root=Path(self.tmp.name);(root/'events').mkdir()
        Image.new('RGB',(256,256),'white').save(root/'page.png')
        source=root/'question.json';source.write_text('{}')
        self.s=ReviewStore.__new__(ReviewStore);self.s.work=root;self.s.bank=root
        self.s.events=root/'events';self.s.lock=threading.Lock();self.s.protected={'1:1'}
        self.s.summary={'source_hashes':{'questions':'fixture','answers':'fixture'}}
        self.s.records={'99:1':{'options':[{'ordinal':1},{'ordinal':2}],
                                  'source_json':str(source),'source_json_sha256':sha(source)}}
        self.s.label_boxes={'f':[5,10,15,70]}
        self.s.fragments={'f':{'fragment_id':'f','page':1,'page_image':'page.png','page_sha256':sha(root/'page.png'),
                               'pixel_size':[256,256],'bbox_px':[0,10,100,70],
                               'rows':[[{'question_bbox_px':[20,20,50,30],'answer_bbox_px':[20,40,50,50],
                                         'question':{'value':1},'answer':{'value':2}}]]}}

    def payload(self):
        return {'source_key':'99:1','correct_ordinal':2,'fragment_id':'f','row':0,'column':0,
                'identity_checked':True,'answer_read_from_scan':True}

    def test_baseline_cannot_be_edited(self):
        p=self.payload();p['source_key']='1:1'
        with self.assertRaisesRegex(ValueError,'immutable'):self.s.confirm(p)
        self.assertEqual(list(self.s.events.iterdir()),[])

    def test_no_implicit_confirmation(self):
        p=self.payload();p['identity_checked']=False
        with self.assertRaisesRegex(ValueError,'attestations'):self.s.confirm(p)

    def test_out_of_range_answer(self):
        p=self.payload();p['correct_ordinal']=5
        with self.assertRaisesRegex(ValueError,'existing numbered option'):self.s.confirm(p)

    def test_unknown_option_labels_block_confirmation(self):
        self.s.records['99:1']['unlabeled_options']=[{'ordinal':None,'body':'TOKEN'}]
        with self.assertRaisesRegex(ValueError,'unresolved'):self.s.confirm(self.payload())

    def test_negative_cell_index(self):
        p=self.payload();p['row']=-1
        with self.assertRaisesRegex(ValueError,'Negative'):self.s.confirm(p)

    def test_cross_page_pair_retains_both_original_sources(self):
        from PIL import Image
        Image.new('RGB',(256,256),(180,180,180)).save(self.s.work/'page2.png')
        self.s.pages={1:self.s.work/'page.png',2:self.s.work/'page2.png'}
        p=self.payload();p.pop('fragment_id');p['cross_page_pair']={
            'label':{'page':1,'bbox_px':[5,5,30,15]},
            'question':{'page':1,'bbox_px':[20,20,50,30]},
            'answer':{'page':2,'bbox_px':[20,40,50,50]}}
        e=self.s.confirm(p);sources=e['evidence']['source_slices']
        self.assertEqual(sources['question']['page'],1)
        self.assertEqual(sources['answer']['page'],2)
        self.assertNotEqual(sources['question']['scan_sha256'],sources['answer']['scan_sha256'])
        self.assertTrue((ROOT/e['scan_path']).is_file())

    def test_invalid_additional_anchor_cannot_create_approval(self):
        self.s.pages={1:self.s.work/'page.png'}
        p=self.payload();p['additional_visual_evidence']=[{'page':1,'bbox_px':[-1,5,30,40]}]
        with self.assertRaisesRegex(ValueError,'additional source'):self.s.confirm(p)
        self.assertEqual(list(self.s.events.iterdir()),[])

    def repair_fixture(self):
        image=self.s.work/'page.png'
        q={'options':[],'unlabeled_options':[{'body':'Fixture A','source_page':1,'source_bbox':[50,20,100,30]},
                                          {'body':'Fixture B','source_page':1,'source_bbox':[50,40,100,50]}]}
        r={'reviewed':True,'question_json_sha256':'a'*64,'question_pdf_sha256':'b'*64,
           'options':[{'ordinal':1,'body':'Fixture A'},{'ordinal':2,'body':'Fixture B'}],
           'label_evidence':[{'ordinal':i+1,'source_page':1,'source_bbox':[20,20+i*20,40,30+i*20],
                             'image_path':str(image.relative_to(ROOT)),'image_sha256':sha(image)} for i in range(2)]}
        return q,r

    def test_native_option_labels_need_explicit_complete_proof(self):
        q,r=self.repair_fixture()
        self.assertEqual(verified_label_options(q,r,'a'*64,'b'*64),r['options'])
        r['label_evidence']=[]
        with self.assertRaisesRegex(ValueError,'Incomplete'):verified_label_options(q,r,'a'*64,'b'*64)

    def test_native_label_cannot_be_reassigned_to_another_option(self):
        q,r=self.repair_fixture();r['options'][0]['body']='Different fixture'
        with self.assertRaisesRegex(ValueError,'does not match'):verified_label_options(q,r,'a'*64,'b'*64)

    def test_changed_supporting_document_prevents_confirmation(self):
        p=self.payload();p['supporting_evidence']=[{'path':str((self.s.work/'page.png').relative_to(ROOT)),'sha256':'0'*64}]
        with self.assertRaisesRegex(ValueError,'Supporting evidence changed'):self.s.confirm(p)
        self.assertEqual(list(self.s.events.iterdir()),[])

    def test_shift_to_different_column_rejected(self):
        self.s.fragments['f']['rows'][0][0]['answer_bbox_px']=[150,40,180,50]
        with self.assertRaisesRegex(ValueError,'same column'):self.s.confirm(self.payload())

    def test_changed_scan_rejected(self):
        (self.s.bank/'page.png').write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError,'changed'):self.s.confirm(self.payload())

    def test_correction_appends_event_without_rewriting_source(self):
        p=self.payload();first=self.s.confirm(p);p['correct_ordinal']=1;second=self.s.confirm(p)
        self.assertNotEqual(first['id'],second['id'])
        self.assertEqual(len(list(self.s.events.iterdir())),2)
        self.assertEqual(self.s.latest()['99:1']['correct_ordinal'],1)
        self.assertEqual(self.s.stats()['supplemental_confirmed'],1)
        self.assertEqual((self.s.bank/'question.json').read_text(),'{}')

    def test_custom_rectangles_must_stay_on_page(self):
        self.assertTrue(valid_box([0,0,20,20],100,100))
        self.assertFalse(valid_box([-1,0,20,20],100,100))
        self.assertFalse(valid_box([0,0,101,20],100,100))


if __name__=='__main__':unittest.main()
