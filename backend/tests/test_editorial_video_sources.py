"""Editorial video links come from an approved immutable record, for offline audit only."""
import copy,unittest
from database.scripts.ranking_video_provenance import question_sources


class Cursor:
    def __init__(self,rows):self.rows=rows
    def fetchone(self):return self.rows[0] if self.rows else None
    def fetchall(self):return self.rows


class Connection:
    def __init__(self,member,legacy=()):self.member=member;self.legacy=list(legacy)
    def execute(self,query,args=None):
        if 'to_regclass' in query:return Cursor([{'name':'synthetic'}])
        if 'FROM hardest_question_source' in query:return Cursor(self.legacy)
        if 'FROM hardest_editorial_member' in query:return Cursor([self.member] if self.member else [])
        raise AssertionError(query)


class EditorialVideoSourceTests(unittest.TestCase):
    def setUp(self):
        self.question={'id':1,'sha256':'a'*64}
        self.source={'youtube_id':'PgW2PEgoUnA','video_title':'Synthetic approved source','start_seconds':125,
                     'mapping_review':{'question_sha256':'a'*64,'status':'verified','method':'frame_text_and_bank_image_review',
                                       'question_text_checked':True,'bank_record_checked':True,'image_checked':True}}
        self.member={'question_sha256':'a'*64,'evidence':{'candidate':{'sources':[self.source]}}}

    def test_verified_editorial_link_preserves_video_and_timestamp_without_a_seed(self):
        rows=question_sources(Connection(self.member),self.question)
        self.assertEqual(len(rows),1);self.assertEqual(rows[0]['start_seconds'],125)
        self.assertEqual(rows[0]['url'],'https://www.youtube.com/watch?v=PgW2PEgoUnA&t=125s')

    def test_stale_unverified_or_unsafe_sources_do_not_publish(self):
        for field,value in [('youtube_id','../bad'),('start_seconds',float('nan')),('start_seconds',-1)]:
            member=copy.deepcopy(self.member);member['evidence']['candidate']['sources'][0][field]=value
            self.assertEqual(question_sources(Connection(member),self.question),[])
        for field,value in [('status','candidate'),('question_sha256','b'*64),('image_checked',False)]:
            member=copy.deepcopy(self.member);member['evidence']['candidate']['sources'][0]['mapping_review'][field]=value
            self.assertEqual(question_sources(Connection(member),self.question),[])
        member=copy.deepcopy(self.member);member['question_sha256']='b'*64
        self.assertEqual(question_sources(Connection(member),self.question),[])

    def test_historical_source_unchanged_and_duplicate_provenance_is_not_repeated(self):
        old={'youtube_id':'PgW2PEgoUnA','video_title':'Synthetic historical','start_seconds':125,
             'evidence':{'question_sha256':'a'*64,'mapping_reviewed':True}}
        self.assertEqual(len(question_sources(Connection(self.member,[old]),self.question)),1)
        self.assertEqual(question_sources(Connection(None,[old]),self.question)[0]['title'],'Synthetic historical')
