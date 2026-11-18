"""Pure selection tests: synthetic identifiers, no database or learner state."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from fastapi import FastAPI
from fastapi.testclient import TestClient
from backend.app.lecture_theory import lecture_topics
from backend.app.theory import theory_router,TheoryStore


def block(i,number,kind='clause',group=None):
    return {'id':i,'number':number,'kind':kind,'group_code':group,'locator':f'synthetic-{i}'}


class LectureTheoryTests(unittest.TestCase):
    def test_explicit_group_preserves_whole_group_and_excludes_other_signs(self):
        sections={33:[block(1,None,'group','33.1'),block(2,'1.1',group='33.1'),block(3,'1.2',group='33.1'),block(4,None,'group','33.2')]}
        video={'mappings':[{'section_number':33,'group_code':'33.1','section_title':'Signs'}],
               'segments':[],'chapters':[{'title':'Група 1. Synthetic','start_seconds':75}]}
        topics=lecture_topics(video,sections,{'33.1':'Synthetic group'})
        self.assertEqual(topics[0]['block_ids'],[1,2,3]);self.assertEqual(topics[0]['start_seconds'],75)

    def test_verified_subparagraph_expands_to_complete_parent_clause_only(self):
        sections={2:[block(1,'2.2'),block(2,'2.3'),block(3,'а)','paragraph'),block(4,'б)','paragraph'),block(5,'2.4')]}
        video={'mappings':[],'chapters':[],'segments':[{'start_seconds':123,'title':'Synthetic safety',
                'references':[{'block_id':3,'section_number':2,'locator':'synthetic-3'}]}]}
        topics=lecture_topics(video,sections,{})
        self.assertEqual(topics[0]['block_ids'],[2,3,4]);self.assertEqual(topics[0]['start_seconds'],123)
        self.assertEqual(topics[0]['basis'],'verified_exact_block_reference')

    def test_similar_chapter_words_or_section_twenty_do_not_create_section_two_timestamp(self):
        video={'mappings':[{'section_number':2,'group_code':'','section_title':'Synthetic'}],
               'segments':[],'chapters':[{'title':'Розділ 20. Synthetic','start_seconds':10},{'title':'Розділ 2.1. Synthetic','start_seconds':20},{'title':'Обов’язки водія','start_seconds':30}]}
        self.assertIsNone(lecture_topics(video,{2:[block(1,'2.1')]},{})[0]['start_seconds'])
        video['chapters'].append({'title':'Розділ 2. Synthetic','start_seconds':40})
        self.assertEqual(lecture_topics(video,{2:[block(1,'2.1')]},{})[0]['start_seconds'],40)

    def test_missing_or_stale_block_does_not_invent_topic(self):
        video={'mappings':[],'chapters':[],'segments':[{'start_seconds':5,'title':'Synthetic',
            'references':[{'block_id':99,'section_number':2,'locator':'absent'}]}]}
        self.assertEqual(lecture_topics(video,{2:[block(1,'2.1')]},{}),[])

    def test_active_exam_rejects_direct_timestamp_before_reading_lecture(self):
        app=FastAPI();app.include_router(theory_router(lambda:None,lambda:None,lambda:SimpleNamespace(pool=object())))
        with patch('backend.app.video_explanations.hints_allowed',return_value=False),patch.object(TheoryStore,'video') as read,TestClient(app) as client:
            self.assertEqual(client.get('/api/theory/videos/1?start=20').status_code,403)
            self.assertEqual(client.get('/api/theory/videos/1?start=0&end=40').status_code,403)
            read.assert_not_called()

    def test_active_exam_requests_untimed_metadata_with_the_existing_guard(self):
        app=FastAPI();app.include_router(theory_router(lambda:None,lambda:None,lambda:SimpleNamespace(pool=object())))
        with patch('backend.app.video_explanations.hints_allowed',return_value=False),patch.object(TheoryStore,'video',return_value={'theory_topics':[],'chapters':[],'segments':[]}) as read,TestClient(app) as client:
            self.assertEqual(client.get('/api/theory/videos/1').status_code,200)
            read.assert_called_once_with(1,0,None,with_video_links=False)
