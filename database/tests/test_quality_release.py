"""QC policy and source-layout regressions; fixtures contain no official questions."""
import copy,json,sys,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from bank_adapter import COMPONENTS,checks_ready
from pdf_text_cleanup import join_pdf_lines,page_counter_chars,without_page_counter
from pdf_illustrations import captioned_figure_specs
from release_quality import stratified_sample
from quality_release_adapter import POLICY,assembly_errors,prepare_quality_bank
from import_official import local_path


class LayoutTests(unittest.TestCase):
    def char(self,text,x=300,top=40,font='Calibri',size=11):
        return dict(text=text,x0=x,top=top,fontname=font,size=size,object_type='char')
    def test_page_counter_must_be_complete_and_match_physical_page(self):
        chars=[self.char('1'),self.char('0',310),self.char('2',310,52)]
        p=SimpleNamespace(chars=chars,width=600,page_number=102)
        self.assertEqual(page_counter_chars(p),chars)
        p.page_number=106;self.assertEqual(page_counter_chars(p),[])
    def test_question_digits_are_preserved_by_font_and_position(self):
        actual=self.char('2');q=self.char('9',font='Times-Roman');margin=self.char('8',x=85)
        p=SimpleNamespace(chars=[actual,q,margin],width=600,page_number=2)
        p.filter=lambda predicate:[c for c in p.chars if predicate(c)]
        self.assertEqual(without_page_counter(p),[q,margin])
    def test_compound_hyphen_retained_but_layout_space_removed(self):
        self.assertEqual(join_pdf_lines('test road-','transport example'),'test road-transport example')
        self.assertEqual(join_pdf_lines('synthetic дорожньо-','транспортний'),'synthetic дорожньо-транспортний')
    def test_enumeration_and_range_not_joined(self):
        self.assertEqual(join_pdf_lines('quad-','and other'),'quad- and other')
        self.assertEqual(join_pdf_lines('квадро-','і інші'),'квадро- і інші')
        self.assertEqual(join_pdf_lines('15-','20 units'),'15- 20 units')
    def test_captions_expand_figure_geometry_and_retain_component_paths(self):
        q={'source_annotations':[{'kind':'numeric_illustration_label','page':1,'text':'9.1 9.2'}],
           'source_blocks':[{'page':1,'text':'9.1 9.2','bbox':[10,50,80,60]}],
           'images':[{'path':'a.png','source_page':1,'source_bbox':[10,10,40,48]},
                     {'path':'b.png','source_page':1,'source_bbox':[50,10,80,48]}]}
        original=copy.deepcopy(q);s=captioned_figure_specs(q)[0]
        self.assertEqual(s['bbox'],[10,10,80,60]);self.assertEqual(s['component_paths'],['a.png','b.png'])
        self.assertEqual(q,original)
    def test_unmatched_caption_is_not_guessed(self):
        q={'source_annotations':[{'kind':'numeric_illustration_label','page':1,'text':'9.1'}], 'source_blocks':[], 'images':[]}
        with self.assertRaises(ValueError):captioned_figure_specs(q)


class SamplingTests(unittest.TestCase):
    def records(self):
        return [{'source_key':f'{sid}:{n}','topic_code':str(sid),'images':[{'role':'illustration'}] if n%2 else []}
                for sid in range(1,6) for n in range(1,41)]
    def test_repeatable_without_replacement_and_covers_every_stratum(self):
        q=self.records();s=stratified_sample(q,150,123)
        self.assertEqual(s,stratified_sample(q,150,123));self.assertEqual(len(set(s['source_keys'])),150)
        self.assertEqual(sum(x['sample_size'] for x in s['strata']),150)
        self.assertTrue(all(x['sample_size']>0 and x['sample_size']<=x['population'] for x in s['strata']))
        self.assertAlmostEqual(sum(x['population'] for x in s['strata']),200)
    def test_singletons_do_not_divide_by_zero(self):
        q=self.records()[:1];self.assertEqual(stratified_sample(q,1,5)['source_keys'],[q[0]['source_key']])
    def test_too_small_or_oversized_sample_refused(self):
        for size in [1,201]:
            with self.assertRaises(ValueError):stratified_sample(self.records(),size,5)


class PolicyTests(unittest.TestCase):
    def checks(self):
        c={k:{'automatic':'passed','review':'verified' if k=='answer' else 'qa_accepted','visual':'not_reviewed'} for k in COMPONENTS}
        c['_quality_policy']={'id':POLICY,'scope':'general_practice','sample_size':150,'unresolved_content':0,'source_bound':True}
        return c
    def test_qc_acceptance_does_not_promote_visual_status(self):
        c=self.checks();original=copy.deepcopy(c);self.assertTrue(checks_ready(c));self.assertEqual(c,original)
        self.assertTrue(all(c[k]['visual']=='not_reviewed' for k in COMPONENTS))
    def test_external_answer_cannot_be_accepted_by_sampling(self):
        c=self.checks();c['answer']['review']='verified_external';self.assertFalse(checks_ready(c))
        c['answer']['review']='qa_accepted';self.assertFalse(checks_ready(c))
    def test_missing_or_incomplete_policy_never_activates(self):
        for key,value in [('sample_size',149),('sample_size',150.5),('sample_size',True),('source_bound','true'),('unresolved_content',1),('scope','category_exam')]:
            c=self.checks();c['_quality_policy'][key]=value;self.assertFalse(checks_ready(c))
        c=self.checks();del c['_quality_policy'];self.assertFalse(checks_ready(c))
    def test_automatic_error_blocks_even_qa_accepted_record(self):
        c=self.checks();c['images']['automatic']='failed';self.assertFalse(checks_ready(c))
    def test_existing_individual_policy_unchanged(self):
        c={k:{'automatic':'passed','review':'verified'} for k in COMPONENTS};self.assertTrue(checks_ready(c))
    def test_source_assembly_detects_truncation_and_option_order(self):
        raw={'99:1':{'options':[], 'source_blocks':[{'text':'1. Synthetic question?','page':1},
              {'text':'1) First','page':1},{'text':'2) Second','page':1}]}}
        q={'source_key':'99:1','body':'Synthetic question?','options':[{'ordinal':1,'body':'First'},{'ordinal':2,'body':'Second'}]}
        self.assertEqual(assembly_errors([q],raw,{}),[])
        q['options'][1]['body']='Sec';self.assertEqual(assembly_errors([q],raw,{}),['99:1'])


class LocalReleaseTests(unittest.TestCase):
    def test_local_final_release_replays_and_forged_answer_is_refused(self):
        path=local_path('quality-release/final-release/bank.json')
        if not path.exists():self.skipTest('Local official data intentionally excluded from Git')
        from quality_release_adapter import read
        bank=read(path);bundle=prepare_quality_bank(path)
        self.assertEqual(len(bundle['records']),2332);self.assertEqual(sum(r['ready_for_use'] for r in bundle['records']),2330)
        self.assertEqual({r['source_key'] for r in bundle['records'] if not r['ready_for_use']},{'53:39','54:24'})
        bad=copy.deepcopy(bank);bad['records'][0]['correct_ordinal']=99
        def load(p):return bad if Path(p)==path else read(p)
        with patch('quality_release_adapter.read',side_effect=load):
            with self.assertRaisesRegex(ValueError,'differs from evidence'):prepare_quality_bank(path)


if __name__=='__main__':unittest.main()
