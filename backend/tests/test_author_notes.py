"""Pure publication checks: no connection to learner data."""
import copy
import unittest
from backend.app.explanations import reviewed_author_note, text_sha


class AuthorNoteTests(unittest.TestCase):
    def setUp(self):
        self.question={'sha256':text_sha('synthetic question')}
        self.explanation_sha=text_sha('synthetic learner explanation')
        self.note={'status':'verified','kind':'outdated_rule','text':'Synthetic confirmed old norm.',
            'source_title':'Synthetic source','source_url':'https://example.org/norm',
            'reviewed_at':'2026-11-18T12:00:00+02:00','reviewed_by':'synthetic reviewer',
            'question_sha256':self.question['sha256'],'explanation_sha256':self.explanation_sha,
            'text_sha256':text_sha('Synthetic confirmed old norm.')}

    def read(self,note):
        return reviewed_author_note({'author_note':note},self.question,self.explanation_sha)

    def test_ordinary_explanations_have_no_label(self):
        for evidence in ({},{'legacy_warning':'Risk in an old review'},{'batch':94}):
            self.assertEqual(reviewed_author_note(evidence,self.question,self.explanation_sha),{})

    def test_only_checked_specific_defects_produce_public_note(self):
        for kind in ('outdated_rule','test_inaccuracy','key_source_conflict'):
            self.note['kind']=kind
            self.assertEqual(set(self.read(self.note)['author_note']),{'text','source_title','source_url'})

    def test_unchecked_stale_unbound_or_unsafe_notes_are_omitted(self):
        for field,value in [('status','candidate'),('kind','author_interpretation'),
            ('question_sha256','0'*64),('explanation_sha256','0'*64),('text','changed'),
            ('reviewed_by',' '),('source_title',''),('reviewed_at','yesterday'),
            ('reviewed_at','2026-11-18T12:00:00'),('source_url','javascript:alert(1)'),
            ('source_url','https://password@example.org/'),('source_url','https://['),('source_url',42)]:
            with self.subTest(field=field,value=value):
                note=copy.deepcopy(self.note);note[field]=value
                self.assertEqual(self.read(note),{})
