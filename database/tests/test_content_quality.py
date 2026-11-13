"""Independent PDF and append-only content review checks using synthetic fixtures."""
import copy,json,sys,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from PIL import Image,ImageDraw
from quality_audit import compact,text_warnings,section_category_candidates,owns,PDFSource,compare_image
from content_review import ContentStore,visual_state
from bank_adapter import fingerprint
from import_official import ROOT,LOCAL,sha


def synthetic_pdf():
    stream=b'BT /F1 12 Tf 290 820 Td (1) Tj ET BT /F1 14 Tf 85 700 Td (1. Synthetic question?) Tj ET'
    objects=[b'<< /Type /Catalog /Pages 2 0 R >>',b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
             b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>',
             b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>',b'<< /Length '+str(len(stream)).encode()+b' >>\nstream\n'+stream+b'\nendstream']
    data=b'%PDF-1.4\n';offsets=[0]
    for i,obj in enumerate(objects,1):offsets.append(len(data));data+=f'{i} 0 obj\n'.encode()+obj+b'\nendobj\n'
    xref=len(data);data+=f'xref\n0 {len(objects)+1}\n0000000000 65535 f \n'.encode()
    for n in offsets[1:]:data+=f'{n:010d} 00000 n \n'.encode()
    return data+f'trailer\n<< /Root 1 0 R /Size 6 >>\nstartxref\n{xref}\n%%EOF\n'.encode()


class QualityTests(unittest.TestCase):
    def test_normalization_does_not_hide_lost_characters_or_hyphens(self):
        self.assertEqual(compact('A \n B'),compact('AB'));self.assertNotEqual(compact('ab-c'),compact('abc'))
    def test_joined_category_heading_and_trolleybus_scope_are_read(self):
        self.assertEqual(section_category_candidates('КАТЕГОРІЙD1, D (synthetic)'),['D1','D'])
        self.assertEqual(section_category_candidates('КАТЕГОРІЇ T (synthetic)'),['T'])
        self.assertEqual(section_category_candidates('Synthetic general heading'),[])
    def test_hyphenated_line_assembly_and_source_punctuation_are_flagged(self):
        self.assertIn('hyphen_space_inside_word',text_warnings('Synthetic- continuation'))
        self.assertIn('unbalanced_brackets',text_warnings('Synthetic?)'))
        self.assertIn('invalid_unicode_or_control',text_warnings('Synthetic\ufffd'))
    def test_image_must_fit_whole_question_interval(self):
        self.assertTrue(owns({'page':1,'top':100},{'page':2,'top':80},2,[20,40,100,70]))
        self.assertFalse(owns({'page':1,'top':100},{'page':2,'top':80},2,[20,40,100,90]))
    def test_independent_pdf_glyph_geometry_excludes_page_number(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'synthetic.pdf';path.write_bytes(synthetic_pdf());source=PDFSource(path)
            try:
                self.assertEqual(source.bounded(1,[80,120,500,160]).strip(),'1. Synthetic question?')
                self.assertNotIn('11.',compact(source.bounded(1,[0,40,595,200])))
            finally:source.close()


class ContentStoreTests(unittest.TestCase):
    def setUp(self):
        LOCAL.mkdir(exist_ok=True);self.temp=tempfile.TemporaryDirectory(prefix='content-tool-test-',dir=LOCAL)
        self.path=Path(self.temp.name).resolve();assert self.path.is_relative_to(LOCAL.resolve())
        self.pdf=self.path/'synthetic.pdf';self.pdf.write_bytes(synthetic_pdf())
        self.q={'source_key':'99:1','body':'Synthetic test question','options':[],'images':[],'categories':[],'source_pages':[1]}
        self.bank=self.path/'bank.json';self.bank.write_text(json.dumps({'records':[self.q]}))
        self.identity={'bank_path':self.bank.relative_to(ROOT).as_posix(),'bank_sha256':sha(self.bank),
                       'pdf_path':self.pdf.relative_to(ROOT).as_posix(),'pdf_sha256':sha(self.pdf)}
        (self.path/'run.json').write_text(json.dumps(self.identity))
        self.row={'source_key':'99:1','record':self.q,'heading_category_candidates':[],
                  'verification':{p:{'visual':'not_reviewed','automatic':'passed','previous_review':'needs_review'} for p in ['text','options','images','category','answer']},
                  'source_fragments':[{'page':1,'bbox':[0,40,595,200]}],'issues':[],'baseline_ready_for_use':False}
        (self.path/'sections').mkdir();(self.path/'sections/99.json').write_text(json.dumps({'records':[self.row]}))
        self.store=ContentStore(self.path)
        image=self.store.evidence/'fixture.png';Image.new('RGB',(5,5),'white').save(image);self.image=image
        manifest={'bank_sha256':sha(self.bank),'pdf_sha256':sha(self.pdf),'audit_record_sha256':fingerprint(self.row),
                  'files':[{'kind':'comparison_sheet','path':image.relative_to(ROOT).as_posix(),'sha256':sha(image)}]}
        self.manifest=self.store.evidence/'99-1.json';self.manifest.write_text(json.dumps(manifest))
    def tearDown(self):
        assert self.path.is_relative_to(LOCAL.resolve());self.temp.cleanup()
    def payload(self,part='text',decision='verified'):
        return {'source_key':'99:1','component':part,'decision':decision,'reviewer':'Synthetic test reviewer',
                'note':'Synthetic explicit inspection','source_identity_checked':True,'all_content_checked':True}
    def test_automatic_structure_never_creates_visual_approval(self):
        self.assertEqual(self.store.summary()['new_records_with_visual_reviews'],0)
        self.assertEqual(self.store.summary()['fully_content_reviewed'],0)
    def test_no_answer_modification_endpoint(self):
        with self.assertRaisesRegex(ValueError,'read-only'):self.store.confirm(self.payload('answer'))
    def test_explicit_checks_are_required(self):
        p=self.payload();p['all_content_checked']=False
        with self.assertRaisesRegex(ValueError,'Explicit review'):self.store.confirm(p)
    def test_append_only_events_and_resume(self):
        before=sha(self.bank);e1=self.store.confirm(self.payload());e2=self.store.confirm(self.payload(decision='needs_review'))
        self.assertNotEqual(e1['id'],e2['id']);self.assertEqual(len(list(self.store.events.glob('*.json'))),2)
        resumed=ContentStore(self.path);self.assertEqual(resumed.latest()[('99:1','text')]['decision'],'needs_review');self.assertEqual(sha(self.bank),before)
    def test_known_approval_is_not_rewritten_as_a_fresh_approval(self):
        self.store.records['99:1']['verification']['text']['visual']='inherited_verified'
        with self.assertRaisesRegex(ValueError,'Existing approvals'):self.store.confirm(self.payload())
    def test_specific_problem_can_override_inherited_state_without_editing_bank(self):
        row=copy.deepcopy(self.row);row['verification']['text']['visual']='inherited_verified'
        self.assertEqual(visual_state(row,'text',{'decision':'needs_review'}),'needs_review')
    def test_heading_categories_cannot_be_assigned_implicitly(self):
        self.store.records['99:1']['heading_category_candidates']=['C1','C']
        with self.assertRaisesRegex(ValueError,'explicit mapping'):self.store.confirm(self.payload('category'))
    def test_absence_of_category_mapping_requires_explicit_confirmation(self):
        with self.assertRaisesRegex(ValueError,'absent category'):self.store.confirm(self.payload('category'))
    def test_modified_bank_prevents_saving_review(self):
        self.bank.write_text('{}')
        with self.assertRaisesRegex(ValueError,'input changed'):self.store.confirm(self.payload())
    def test_modified_evidence_prevents_reusing_approval(self):
        self.store.confirm(self.payload());self.image.write_bytes(b'changed image')
        with self.assertRaisesRegex(ValueError,'evidence changed'):self.store.latest()
    def test_modified_audit_payload_prevents_loading_tool(self):
        row=copy.deepcopy(self.row);row['record']['body']='Changed synthetic question'
        (self.path/'sections/99.json').write_text(json.dumps({'records':[row]}))
        with self.assertRaisesRegex(ValueError,'payload differs'):ContentStore(self.path)


if __name__=='__main__':unittest.main()
