import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from audit_review_materials import answer_content, assess_groups, subject


def option(ordinal, body, correct=False):
    return {'ordinal':ordinal,'body':body,'is_correct':correct}


class ReviewMaterialInventoryTests(unittest.TestCase):
    def test_composite_answer_includes_selected_options_only(self):
        options = [option(1,'Правила дорожнього руху.'), option(2,'Правила перевезення небезпечних вантажів.'),
                   option(3,'Правила технічної експлуатації трамвая.'), option(4,'Відповіді 1 і 3.',True)]
        answer, rejected, ordinals = answer_content(options)
        self.assertEqual(ordinals,[1,3,4])
        self.assertIn('Правила дорожнього руху',answer)
        self.assertIn('перевезення небезпечних вантажів',rejected)
        row = {'source_key':'60:16','body':'Яких правил зобов’язаний дотримуватися водій трамвая?',
               'exam_section':60,'options':options}
        classification = subject(row,{},[])
        self.assertEqual(classification['primary'],'transport')
        self.assertIn('pdr',classification['secondary'])
        self.assertTrue(classification['needs_review'])

    def test_negative_summary_is_a_single_answer(self):
        options = [option(1,'А'),option(2,'Б'),option(3,'Усі відповіді неправильні.',True)]
        self.assertEqual(answer_content(options)[2],[3])

    def test_medical_topic_does_not_relabel_the_obligation_after_a_crash(self):
        question = {'source_key':'37:51','body':'Що зобов’язаний зробити водій після ДТП?',
                    'exam_section':37,'options':[option(1,'Ужити заходів для надання домедичної допомоги.',True)]}
        classification = subject(question,{},[{'section_number':2}])
        self.assertEqual(classification['primary'],'pdr')
        self.assertIn('medicine',classification['secondary'])

    def test_standalone_material_needs_current_source_and_expert_proof(self):
        source = {'url':'https://example.test/manual','evidence_sha256':'s'}
        group = {'id':'clinical','domain':'medicine','questions':['37:1'],'sources':[source]}
        proof = {'review_status':'verified','review_method':'content_review','question_sha256':'q',
                 'source_url':source['url'],'source_sha256':'s','expert_required':True,'expert_review_recorded':False}
        row = {'id':1,'source_key':'37:1','question_sha256':'q','subject':{'primary':'medicine','needs_review':False},
               'readiness':'C','explanation_record':proof,'explanation_available':True,'question_images':[],
               'videos':[],'proposed_groups':[],
               'semantic_audit':{'status':'matches_current_rule','matches_current_record':True}}
        self.assertEqual(assess_groups([row],[group])[0]['status'],'needs_editorial_review')
        self.assertEqual(row['readiness'],'C')
        proof['expert_review_recorded']=True
        row['semantic_audit']['matches_current_record']=False
        self.assertEqual(assess_groups([row],[group])[0]['status'],'needs_editorial_review')
        self.assertEqual(row['readiness'],'C')
