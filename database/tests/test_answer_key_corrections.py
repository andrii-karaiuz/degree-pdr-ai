import copy
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from answer_key_corrections import require_corrected_key


class AnswerCorrectionTests(unittest.TestCase):
    def question(self, correct):
        return {'source_key':'33:293','correct_ordinal':correct,'options':[
            {'ordinal':i,'is_correct':i==correct} for i in range(1,6)]}

    def test_source_confirmed_option_five_is_accepted(self):
        require_corrected_key(self.question(5))

    def test_previous_option_three_is_rejected(self):
        with self.assertRaisesRegex(ValueError,'33:293'):
            require_corrected_key(self.question(3))

    def test_changed_ordinal_without_changed_flags_is_rejected(self):
        question=self.question(3);question['correct_ordinal']=5
        with self.assertRaises(ValueError):require_corrected_key(question)

    def test_other_disputed_answers_are_not_changed(self):
        question=self.question(2);question['source_key']='55:4';before=copy.deepcopy(question)
        require_corrected_key(question)
        self.assertEqual(question,before)

    def test_real_import_validator_rejects_a_checksummed_regression(self):
        from category_postgres_importer import validate_bundle
        from bank_adapter import fingerprint
        question=self.question(3)
        bundle={'format':'degree-pdr-import/1','global_errors':[],
            'expected_question_count':1,'records':[{'source_key':'33:293','payload':question}]}
        bundle['bundle_sha256']=fingerprint(bundle)
        with self.assertRaisesRegex(ValueError,'33:293'):validate_bundle(bundle)

    def test_real_current_artifact_has_five_and_original_scan_evidence(self):
        import json
        from answer_key_corrections import corrected_event_answer
        root=Path(__file__).resolve().parents[2]
        path=root/'database/generated/quality-release/final-release/bank.json'
        if not path.exists():self.skipTest('Private official bank is not distributed in Git')
        q=next(q for q in json.loads(path.read_text(encoding='utf8'))['records'] if q['source_key']=='33:293')
        require_corrected_key(q)
        event=json.loads((root/q['answer_evidence']['review_event']).read_text(encoding='utf8'))
        self.assertEqual(event['correct_ordinal'],3)  # immutable historical evidence
        self.assertEqual(corrected_event_answer(q,event),5)
        bad=copy.deepcopy(q);bad['answer_evidence']['authorized_correction']['key_pdf_sha256']='0'*64
        self.assertEqual(corrected_event_answer(bad,event),3)

    def test_user_confirmed_56_17_cannot_regress_to_four(self):
        q={'source_key':'56:17','correct_ordinal':1,'options':[{'ordinal':i,'is_correct':i==1} for i in range(1,5)]}
        require_corrected_key(q)
        old=copy.deepcopy(q);old['correct_ordinal']=4
        for o in old['options']:o['is_correct']=o['ordinal']==4
        with self.assertRaisesRegex(ValueError,'56:17'):require_corrected_key(old)

    def test_53_37_is_user_retained_three_with_open_official_discrepancy(self):
        q={'source_key':'53:37','correct_ordinal':3,'official_key_2025_verified':False,
           'options':[{'ordinal':i,'is_correct':i==3} for i in range(1,4)]}
        require_corrected_key(q)
        q['official_key_2025_verified']=True
        with self.assertRaisesRegex(ValueError,'open official PDF discrepancy'):require_corrected_key(q)

    def test_56_17_import_rejects_even_a_newly_checksummed_wrong_bundle(self):
        from category_postgres_importer import validate_bundle
        from bank_adapter import fingerprint
        q={'source_key':'56:17','correct_ordinal':4,'options':[{'ordinal':i,'is_correct':i==4} for i in range(1,5)]}
        b={'format':'degree-pdr-import/1','global_errors':[],'expected_question_count':1,
           'records':[{'source_key':'56:17','payload':q}]};b['bundle_sha256']=fingerprint(b)
        with self.assertRaisesRegex(ValueError,'56:17'):validate_bundle(b)

    def test_real_current_56_key_and_53_open_discrepancy_keep_original_events(self):
        import json
        from answer_key_corrections import corrected_event_answer
        root=Path(__file__).resolve().parents[2];path=root/'database/generated/quality-release/final-release/bank.json'
        if not path.exists():self.skipTest('Private source artifacts are not distributed in Git')
        bykey={q['source_key']:q for q in json.loads(path.read_text(encoding='utf8'))['records']}
        q=bykey['56:17'];require_corrected_key(q)
        event=json.loads((root/q['answer_evidence']['review_event']).read_text(encoding='utf8'))
        self.assertEqual(event['correct_ordinal'],4);self.assertEqual(corrected_event_answer(q,event),1)
        bad=copy.deepcopy(q);bad['answer_evidence']['authorized_correction']['key_pdf_sha256']='0'*64
        self.assertEqual(corrected_event_answer(bad,event),4)
        q=bykey['53:37'];require_corrected_key(q)
        self.assertEqual(q['correct_ordinal'],3);self.assertFalse(q['official_key_2025_verified'])
        self.assertEqual(q['answer_evidence']['source_discrepancy']['status'],'open')


if __name__=='__main__':unittest.main()
