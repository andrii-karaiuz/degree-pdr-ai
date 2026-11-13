import base64,copy,hashlib,os,tempfile,unittest
from pathlib import Path
import psycopg
from fastapi.testclient import TestClient
from backend.app.config import Settings,PROJECT_ROOT
from backend.app.main import create_app
from backend.app.media import ImageStore,ImageUnavailable
from backend.app.repository import QuestionNotFound,TopicNotFound

PNG=base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aQncAAAAASUVORK5CYII=')


class FakeRepository:
    def __init__(self,asset):self.asset=asset;self.down=False
    def health(self):
        if self.down:raise psycopg.OperationalError('synthetic secret password should not be returned')
    def categories(self,mode='practice'):return [{'code':'B','topic_count':1,'question_count':1}]
    def topics(self,categories=(),mode='practice'):
        self.health();return [{'id':11,'code':'99','title':'Synthetic topic','question_count':1}]
    def questions(self,topic_id,page,page_size,categories=(),mode='practice'):
        self.health()
        if topic_id!=11:raise TopicNotFound()
        rows=[] if page>1 else [{'id':7,'topic_id':11,'source_key':'99:1','body':'Synthetic question?',
            'options':[{'ordinal':1,'body':'Synthetic A','is_correct':True},{'ordinal':2,'body':'Synthetic B','is_correct':False}],
            'images':[copy.deepcopy(self.asset)],'correct_ordinal':1,'answer_evidence':'must never leave GET'}]
        return 1,rows
    def answer_options(self,question_id,categories=(),mode='practice'):
        if question_id!=7:raise QuestionNotFound()
        return 3,[{'ordinal':1,'body':'Synthetic A','is_correct':True},{'ordinal':2,'body':'Synthetic B','is_correct':False}]
    def image(self,media_id):return self.asset if media_id==9 else None


class APITests(unittest.TestCase):
    def setUp(self):
        parent=PROJECT_ROOT/'database/generated';parent.mkdir(exist_ok=True)
        self.tmp=tempfile.TemporaryDirectory(prefix='backend-test-',dir=parent);self.root=Path(self.tmp.name).resolve()
        self.media=self.root/'media';self.media.mkdir();self.path=self.media/'figure.png';self.path.write_bytes(PNG)
        self.asset={'id':9,'ordinal':1,'local_path':'media/figure.png','sha256':hashlib.sha256(PNG).hexdigest()}
        self.repo=FakeRepository(self.asset);self.app=create_app(Settings(_env_file=None),self.repo)
        self.client=TestClient(self.app);self.client.__enter__();self.app.state.images=ImageStore(self.media,self.root)
    def tearDown(self):
        self.client.__exit__(None,None,None)
        assert self.root.is_relative_to((PROJECT_ROOT/'database/generated').resolve());self.tmp.cleanup()
    def test_health(self):self.assertEqual(self.client.get('/api/health').json(),{'status':'ok','database':'ok'})
    def test_health_and_db_failure_are_sanitized(self):
        self.repo.down=True
        for url in ['/api/health','/api/topics']:
            r=self.client.get(url);self.assertEqual(r.status_code,503);self.assertNotIn('secret',r.text)
    def test_topics_have_active_counts(self):self.assertEqual(self.client.get('/api/topics').json()[0]['question_count'],1)
    def test_get_filters_all_private_answer_fields(self):
        r=self.client.get('/api/questions?topic_id=11');self.assertEqual(r.status_code,200)
        for field in ['is_correct','correct_ordinal','answer_evidence','local_path','sha256']:self.assertNotIn(field,r.text)
        self.assertEqual(r.json()['items'][0]['images'][0]['url'],'/api/images/9')
    def test_page_beyond_end_is_empty(self):
        r=self.client.get('/api/questions?topic_id=11&page=2');self.assertEqual(r.status_code,200);self.assertEqual(r.json()['items'],[])
    def test_unknown_topic(self):self.assertEqual(self.client.get('/api/questions?topic_id=12').status_code,404)
    def test_invalid_pagination_and_injection_are_rejected(self):
        for query in ['','topic_id=0','topic_id=11&page=0','topic_id=11&page_size=101','topic_id=1%3BDROP%20TABLE%20question','topic_id=11&page=1000001']:
            self.assertEqual(self.client.get('/api/questions?'+query).status_code,422)
    def test_correct_submission_reveals_answer_only_after_submit(self):
        r=self.client.post('/api/answers',json={'question_id':7,'selected_ordinal':1,'elapsed_ms':80})
        self.assertEqual(r.status_code,200);self.assertTrue(r.json()['is_correct']);self.assertEqual(r.json()['correct_ordinal'],1)
        self.assertFalse(r.json()['history_saved'])
    def test_incorrect_submission_reveals_existing_correct_option(self):
        r=self.client.post('/api/answers',json={'question_id':7,'selected_ordinal':2})
        self.assertFalse(r.json()['is_correct']);self.assertEqual(r.json()['correct_answer'],{'ordinal':1,'body':'Synthetic A'})
    def test_nonexistent_active_question_never_reveals_answer(self):
        r=self.client.post('/api/answers',json={'question_id':8,'selected_ordinal':1});self.assertEqual(r.status_code,404);self.assertNotIn('correct',r.text)
    def test_option_not_belonging_to_question_never_reveals_answer(self):
        r=self.client.post('/api/answers',json={'question_id':7,'selected_ordinal':3});self.assertEqual(r.status_code,422);self.assertNotIn('correct',r.text)
    def test_invalid_submissions(self):
        for data in [{'question_id':7,'selected_ordinal':0},{'question_id':7,'selected_ordinal':True},
                     {'question_id':7,'selected_ordinal':1,'elapsed_ms':-1},{'question_id':7.0,'selected_ordinal':1},
                     {'question_id':7,'selected_ordinal':1,'learner_id':'untrusted'},
                     {'question_id':2**64,'selected_ordinal':1}]:self.assertEqual(self.client.post('/api/answers',json=data).status_code,422)
    def test_answer_history_extension_receives_validated_attempt(self):
        attempts=[]
        class Recorder:
            def record(self,attempt):attempts.append(attempt);return True
        self.app.state.history=Recorder()
        r=self.client.post('/api/answers',json={'question_id':7,'selected_ordinal':2,'elapsed_ms':90})
        self.assertTrue(r.json()['history_saved']);self.assertEqual(len(attempts),1)
        self.assertEqual((attempts[0].release_id,attempts[0].question_id,attempts[0].elapsed_ms),(3,7,90))
        self.assertIsNotNone(attempts[0].answered_at.tzinfo)
        self.client.post('/api/answers',json={'question_id':7,'selected_ordinal':4});self.assertEqual(len(attempts),1)
    def test_image_stream_and_headers(self):
        r=self.client.get('/api/images/9');self.assertEqual(r.status_code,200);self.assertEqual(r.content,PNG)
        self.assertEqual(r.headers['content-type'],'image/png');self.assertEqual(r.headers['x-content-type-options'],'nosniff')
    def test_unknown_image(self):self.assertEqual(self.client.get('/api/images/10').status_code,404)
    def test_arbitrary_paths_are_not_a_route(self):
        for url in ['/database/raw/source.pdf','/api/images/..%2Fsecret','/api/images/C:%5Csecret']:
            self.assertIn(self.client.get(url).status_code,[404,422])
    def test_missing_image_avoids_incomplete_question(self):
        self.path.unlink();self.assertEqual(self.client.get('/api/images/9').status_code,404)
        self.assertEqual(self.client.get('/api/questions?topic_id=11').status_code,503)
    def test_corrupted_image_is_rejected(self):
        self.path.write_bytes(b'corrupt');self.assertEqual(self.client.get('/api/images/9').status_code,404)
    def test_path_traversal_absolute_and_windows_paths_are_rejected(self):
        for name in ['../outside.png',str(self.path),'C:/Windows/secret.png','//server/share/secret.png']:
            self.asset['local_path']=name;r=self.client.get('/api/images/9');self.assertEqual(r.status_code,404);self.assertNotIn(str(self.root),r.text)
    def test_hash_alone_does_not_allow_nonimage(self):
        p=self.media/'not-image.svg';p.write_bytes(b'<script>unsafe</script>');self.asset.update(local_path='media/not-image.svg',sha256=hashlib.sha256(p.read_bytes()).hexdigest())
        self.assertEqual(self.client.get('/api/images/9').status_code,404)
    def test_swagger_and_openapi(self):
        self.assertEqual(self.client.get('/docs').status_code,200)
        paths=self.client.get('/openapi.json').json()['paths'];self.assertIn('/api/answers',paths);self.assertNotIn('get',paths['/api/answers'])
    def test_symlink_cannot_escape_media_root(self):
        outside=self.root/'outside.png';outside.write_bytes(PNG);link=self.media/'linked.png'
        try:link.symlink_to(outside)
        except OSError:self.skipTest('Windows token does not allow creating a symlink')
        self.asset['local_path']='media/linked.png';self.assertEqual(self.client.get('/api/images/9').status_code,404)


class SettingsTests(unittest.TestCase):
    def test_project_relative_paths_do_not_follow_cwd(self):
        s=Settings(_env_file=None,passfile=Path('database/data/file.pgpass'),media_root=Path('database/generated'))
        self.assertEqual(s.passfile,PROJECT_ROOT/'database/data/file.pgpass');self.assertTrue(s.media_root.is_absolute())
    def test_password_and_url_are_redacted_and_sessions_are_read_only(self):
        s=Settings(_env_file=None,password='synthetic-secret',database_url='postgresql://u:synthetic-secret@127.0.0.1/example')
        self.assertNotIn('synthetic-secret',repr(s));self.assertIn('default_transaction_read_only=on',s.connection_kwargs()['options'])
    def test_explicit_url_credentials_take_precedence(self):
        s=Settings(_env_file=None,password='environment-value',database_url='postgresql://u:url-value@127.0.0.1/example')
        self.assertEqual(s.connection_kwargs()['password'],'url-value')


if __name__=='__main__':unittest.main()
