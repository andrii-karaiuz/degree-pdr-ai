"""Cookie-owned preferences and explicit two-stage, scoped progress management."""
import hashlib,json,secrets
from typing import Literal
from datetime import datetime,timezone
from fastapi import HTTPException
from pydantic import BaseModel,ConfigDict,Field,model_validator
from psycopg.types.json import Jsonb
from .categories import VehicleCategory,category_codes
from .learning import LearningConflict, PROGRESS_PERCENT

DEFAULTS={'categories':[],'question_count':'20','auto_advance':False,'sound_enabled':False,'color_scheme':'system','text_size':'standard'}
ResetScope=Literal['tests','bookmarks','exams','all']
PartialReset=Literal['tests','bookmarks','exams']
RESET_ORDER=('tests','bookmarks','exams')
PRESERVED={
    'tests':['bookmarks','exams','preferences','theory'],
    'bookmarks':['tests','exams','preferences','theory'],
    'exams':['tests','bookmarks','preferences','theory'],
    'all':['profile','cookie'],
}
PERSONAL_TABLES=('learning_attempt','learning_run','learning_bookmark','exam_attempt',
    'regulation_bookmark','regulation_progress','regulation_preference','user_preference')
class PreferenceWrite(BaseModel):
    model_config=ConfigDict(extra='forbid')
    categories:list[VehicleCategory]|None=Field(default=None,max_length=14)
    question_count:Literal['10','20','all']|None=None
    auto_advance:bool|None=Field(default=None,strict=True)
    sound_enabled:bool|None=Field(default=None,strict=True)
    color_scheme:Literal['light','dark','system']|None=None
    text_size:Literal['small','standard','large']|None=None
    expected_revision:int|None=Field(default=None,ge=0,strict=True)
    @model_validator(mode='after')
    def nonempty(self):
        if not self.model_fields_set-{'expected_revision'} or any(getattr(self,k) is None for k in self.model_fields_set-{'expected_revision'}):raise ValueError('Supply explicit non-null preference values')
        return self
class ResetSelection(BaseModel):
    model_config=ConfigDict(extra='forbid')
    scope:ResetScope|None=None
    scopes:list[PartialReset]|None=Field(default=None,min_length=1,max_length=3)
    @model_validator(mode='after')
    def explicit_selection(self):
        if (self.scope is None)==(self.scopes is None):raise ValueError('Supply exactly one of scope or scopes')
        if self.scopes and len(self.scopes)!=len(set(self.scopes)):raise ValueError('Duplicate reset selection')
        return self
    def selection_key(self):return self.scope or '+'.join(s for s in RESET_ORDER if s in self.scopes)
class ClearPrepare(ResetSelection):
    confirmation:Literal['prepare']
class ClearConfirm(ResetSelection):
    confirmation_token:str=Field(pattern=r'^[A-Za-z0-9_-]{43}$')
    confirmation_text:Literal['ОЧИСТИТИ']

def preview_fingerprint(preview):return hashlib.sha256(json.dumps(preview,sort_keys=True,default=str).encode()).hexdigest()
def preserved(scope):
    if scope=='all':return PRESERVED['all']
    chosen=scope.split('+')
    return [k for k in ('tests','bookmarks','exams','preferences','theory') if k not in chosen]

class PreferenceStore:
    def __init__(self,learning):self.learning=learning;self.pool=learning.pool
    @staticmethod
    def read_in(c,profile):
        row=c.execute('SELECT categories,question_count,auto_advance,sound_enabled,color_scheme,text_size,revision FROM user_preference WHERE profile_id=%s',(profile,)).fetchone()
        return {**row,'initialized':True} if row else {**DEFAULTS,'revision':0,'initialized':False}
    def read(self,profile):
        with self.pool.connection() as c:return self.read_in(c,profile)
    def save(self,profile,submission):
        with self.pool.connection() as c,c.transaction():
            return self.save_in(c,profile,submission)
    @staticmethod
    def save_in(c,profile,submission,*,replay=False):
        patch=submission.model_dump(exclude_unset=True,exclude={'expected_revision'},mode='json')
        if 'categories' in patch:patch['categories']=category_codes(patch['categories'])
        c.execute('SELECT id FROM anonymous_profile WHERE id=%s FOR UPDATE',(profile,))
        current=PreferenceStore.read_in(c,profile)
        values={k:patch.get(k,current[k]) for k in DEFAULTS}
        if replay and all(values[k]==current[k] for k in DEFAULTS):
            return current
        if submission.expected_revision is not None and submission.expected_revision!=current['revision']:
            message=('Налаштування змінено на сервері. Локальні зміни збережено.' if replay else
                     'Налаштування змінено в іншій вкладці. Оновіть їх перед збереженням.')
            raise LearningConflict(message)
        c.execute('''INSERT INTO user_preference(profile_id,categories,question_count,auto_advance,sound_enabled,color_scheme,text_size)
            VALUES(%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(profile_id) DO UPDATE SET categories=excluded.categories,
            question_count=excluded.question_count,auto_advance=excluded.auto_advance,sound_enabled=excluded.sound_enabled,
            color_scheme=excluded.color_scheme,text_size=excluded.text_size,revision=user_preference.revision+1,updated_at=clock_timestamp()''',(profile,)+tuple(values[k] for k in DEFAULTS))
        return PreferenceStore.read_in(c,profile)
    def reset(self,profile):return self.save(profile,PreferenceWrite(**DEFAULTS))
    def statistics(self,profile,categories):
        query,args=self.learning.scope(profile,categories,'practice')
        with self.pool.connection() as c,c.transaction():
            c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
            selected=c.execute(query+f''' SELECT count(*) AS total_questions,count(*) FILTER(WHERE attempt_count>0) AS answered_unique,
                count(*) FILTER(WHERE correct_count>0) AS correct_unique,
                coalesce(sum(correct_count),0) AS correct_answers,coalesce(sum(mistake_count),0) AS incorrect_answers,
                count(*) FILTER(WHERE bookmarked) AS bookmarked,
                {PROGRESS_PERCENT} AS progress_percent FROM scoped''',args).fetchone()
            overall=c.execute('''SELECT count(DISTINCT question_id) AS answered_unique,
                count(DISTINCT question_id) FILTER(WHERE is_correct) AS correct_unique,count(*) FILTER(WHERE is_correct) AS correct_answers,
                count(*) FILTER(WHERE NOT is_correct) AS incorrect_answers FROM learning_attempt WHERE profile_id=%s
                AND NOT EXISTS (SELECT 1 FROM study_pilot_run p WHERE p.run_id=learning_attempt.run_id)''',(profile,)).fetchone()
            overall['bookmarked']=c.execute('SELECT count(*) n FROM learning_bookmark WHERE profile_id=%s',(profile,)).fetchone()['n']
            overall['completed_exams']=c.execute("SELECT count(*) n FROM exam_attempt WHERE profile_id=%s AND status<>'active'",(profile,)).fetchone()['n']
            selected['completed_exams']=c.execute("SELECT count(*) n FROM exam_attempt WHERE profile_id=%s AND status<>'active' AND category_code=ANY(%s::text[])",(profile,list(categories))).fetchone()['n']
        return {'overall':overall,'selected_categories':list(categories),'selected':selected if categories else None}
    @staticmethod
    def preview_in(c,profile):
        attempts=c.execute('''SELECT count(*) AS answers,count(DISTINCT a.question_id) AS questions,
            count(*) FILTER(WHERE r.mode='practice') AS test_answers,
            count(*) FILTER(WHERE r.mode='exam') AS exam_answers
            FROM learning_attempt a JOIN learning_run r ON r.id=a.run_id WHERE a.profile_id=%s''',(profile,)).fetchone()
        runs=c.execute('''SELECT count(*) FILTER(WHERE mode='practice') AS training_sessions,
            count(*) FILTER(WHERE mode='exam') AS exam_sessions FROM learning_run WHERE profile_id=%s''',(profile,)).fetchone()
        counts={table:c.execute('SELECT count(*) n FROM '+table+' WHERE profile_id=%s',(profile,)).fetchone()['n']
                for table in ('learning_bookmark','regulation_bookmark','regulation_progress')}
        # Count alone cannot detect a bookmark being exchanged for another one,
        # or a preference edit while the confirmation is open. Hash actual rows.
        fingerprint={table:c.execute("SELECT md5(coalesce(string_agg(md5(row_to_json(t)::text),'' ORDER BY md5(row_to_json(t)::text)),'')) AS digest FROM "+table+' t WHERE profile_id=%s',(profile,)).fetchone()['digest'] for table in PERSONAL_TABLES}
        return {**attempts,**runs,'bookmarks':counts['learning_bookmark'],'theory_bookmarks':counts['regulation_bookmark'],
            'reading_progress':counts['regulation_progress'],'_fingerprint':fingerprint}
    def active_in(self,c,profile):
        # The explicit reset removes suspended review runs directly. A reset does not
        # require (or permit) completing an unanswered review as a side effect.
        exclude_reviews = ('''AND NOT EXISTS(SELECT 1 FROM review_plan p WHERE p.run_id=r.id)'''
                           if getattr(self.learning,'accounts_enabled',False) else '')
        return c.execute(f'''SELECT r.id,r.mode,r.run_type,r.started_at,
            (SELECT count(*) FROM learning_attempt a WHERE a.run_id=r.id) AS answers
            FROM learning_run r WHERE r.profile_id=%s AND (r.finished_at IS NULL OR EXISTS
            (SELECT 1 FROM exam_attempt e WHERE e.run_id=r.id AND e.status='active'))
            {exclude_reviews} ORDER BY r.started_at,r.id''',(profile,)).fetchall()
    def reset_status(self,profile):
        with self.pool.connection() as c,c.transaction():
            c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
            preview=self.preview_in(c,profile)
            return {'active_sessions':self.active_in(c,profile),'preview':{k:v for k,v in preview.items() if not k.startswith('_')}}
    def prepare_clear(self,profile,scope):
        token=secrets.token_urlsafe(32)
        with self.pool.connection() as c,c.transaction():
            c.execute('SELECT id FROM anonymous_profile WHERE id=%s FOR UPDATE',(profile,))
            if self.active_in(c,profile):raise LearningConflict('Спочатку завершіть або скасуйте всі активні тести та іспити.')
            preview=self.preview_in(c,profile)
            row=c.execute('''INSERT INTO progress_clear_challenge(profile_id,token_sha256,prepared_fingerprint,scope)
                VALUES(%s,%s,%s,%s) RETURNING expires_at''',(profile,hashlib.sha256(token.encode()).hexdigest(),preview_fingerprint(preview),scope)).fetchone()
        return {'confirmation_token':token,'scope':scope,'expires_at':row['expires_at'],
            'preview':{k:v for k,v in preview.items() if not k.startswith('_')},'preserved':preserved(scope)}
    def clear(self,profile,submission):
        # All writers of personal state take this same profile lock. Deletion,
        # retry tombstones, defaults and token consumption share one transaction.
        with self.pool.connection() as c,c.transaction():
            c.execute('SELECT id FROM anonymous_profile WHERE id=%s FOR UPDATE',(profile,))
            row=c.execute('SELECT * FROM progress_clear_challenge WHERE token_sha256=%s AND profile_id=%s FOR UPDATE',(hashlib.sha256(submission.confirmation_token.encode()).hexdigest(),profile)).fetchone()
            scope=submission.selection_key()
            if row is None or row['scope']!=scope:raise HTTPException(403,'Підтвердження не відповідає цій дії очищення')
            if row['used_at']:return {**row['result'],'preferences':self.read_in(c,profile),'repeated':True}
            if row['expires_at']<=datetime.now(timezone.utc):raise LearningConflict('Час підтвердження минув. Почніть підтвердження знову.')
            if self.active_in(c,profile):raise LearningConflict('Спочатку завершіть або скасуйте всі активні тести та іспити.')
            preview=self.preview_in(c,profile)
            if preview_fingerprint(preview)!=row['prepared_fingerprint']:raise LearningConflict('Дані змінилися після відкриття підтвердження. Перевірте оновлені дані.')
            chosen=set(scope.split('+'));removed={}
            if chosen&{'tests','exams','all'}:
                mode=None if scope=='all' or {'tests','exams'}<=chosen else 'practice' if 'tests' in chosen else 'exam'
                args=(profile,mode,mode)
                where='r.profile_id=%s AND (%s::text IS NULL OR r.mode=%s)'
                c.execute('INSERT INTO cleared_run_request(profile_id,request_id) SELECT r.profile_id,r.request_id FROM learning_run r WHERE '+where+' ON CONFLICT DO NOTHING',args)
                removed['answers']=c.execute('DELETE FROM learning_attempt a USING learning_run r WHERE a.run_id=r.id AND '+where,args).rowcount
                removed['exams']=c.execute('DELETE FROM exam_attempt e USING learning_run r WHERE e.run_id=r.id AND '+where,args).rowcount
                c.execute('DELETE FROM learning_run_question q USING learning_run r WHERE q.run_id=r.id AND '+where,args)
                removed['sessions']=c.execute('DELETE FROM learning_run r WHERE '+where,args).rowcount
                if getattr(self.learning,'accounts_enabled',False) and mode!='exam':
                    c.execute('DELETE FROM review_lesson WHERE account_id=%s',(profile,))
                    c.execute('DELETE FROM review_plan WHERE account_id=%s',(profile,))
                    c.execute('DELETE FROM review_schedule WHERE account_id=%s',(profile,))
            if chosen&{'bookmarks','all'}:
                removed['bookmarks']=c.execute('DELETE FROM learning_bookmark WHERE profile_id=%s',(profile,)).rowcount
            if scope=='all':
                if getattr(self.learning,'accounts_enabled',False):
                    c.execute('DELETE FROM review_theory_seen WHERE account_id=%s',(profile,))
                for table in ('regulation_bookmark','regulation_progress','regulation_preference'):
                    removed[table]=c.execute('DELETE FROM '+table+' WHERE profile_id=%s',(profile,)).rowcount
                # Keep an initialized defaults row and increase its revision so
                # stale local categories / delayed PATCHes cannot undo the reset.
                c.execute('''INSERT INTO user_preference(profile_id,auto_advance) VALUES(%s,%s) ON CONFLICT(profile_id) DO UPDATE SET
                    categories='{}',question_count='20',auto_advance=excluded.auto_advance,sound_enabled=false,
                    color_scheme='system',text_size='standard',revision=user_preference.revision+1,updated_at=clock_timestamp()''',
                    (profile,DEFAULTS['auto_advance']))
                c.execute('UPDATE progress_clear_challenge SET expires_at=clock_timestamp() WHERE profile_id=%s AND used_at IS NULL AND token_sha256<>%s',(profile,row['token_sha256']))
            result={'cleared':True,'scope':scope,'removed':removed,'preserved':preserved(scope),'preferences':self.read_in(c,profile)}
            c.execute('UPDATE progress_clear_challenge SET used_at=clock_timestamp(),result=%s WHERE token_sha256=%s AND profile_id=%s',(Jsonb(result),row['token_sha256'],profile))
            return result

def preferences_router(profile,writer,learning,selected_categories):
    from typing import Annotated
    from fastapi import APIRouter,Depends,Query,Request
    from .search import SearchStore,SearchMatch,SearchMaterial,SearchSort,require_search_admin
    router=APIRouter(tags=['Пошук і параметри'])
    def preferences(s=Depends(learning)):return PreferenceStore(s)
    @router.get('/api/me/preferences')
    def read(identity=Depends(profile),s=Depends(preferences)):return s.read(identity)
    @router.patch('/api/me/preferences')
    def write(body:PreferenceWrite,identity=Depends(writer),s=Depends(preferences)):return s.save(identity,body)
    @router.post('/api/me/preferences/reset')
    def reset(identity=Depends(writer),s=Depends(preferences)):return s.reset(identity)
    @router.get('/api/me/statistics')
    def statistics(categories=Depends(selected_categories),identity=Depends(profile),s=Depends(preferences)):
        return s.statistics(identity,categories or s.read(identity)['categories'])
    @router.post('/api/me/progress/prepare')
    def prepare(body:ClearPrepare,identity=Depends(writer),s=Depends(preferences)):return s.prepare_clear(identity,body.selection_key())
    @router.get('/api/me/progress/reset-status')
    def reset_status(identity=Depends(profile),s=Depends(preferences)):return s.reset_status(identity)
    @router.post('/api/me/progress/clear')
    def clear(body:ClearConfirm,identity=Depends(writer),s=Depends(preferences)):return s.clear(identity,body)
    @router.get('/api/search/questions')
    def search(request:Request,q:Annotated[str,Query(max_length=200)]='',match:SearchMatch='words',sort:SearchSort='relevance',
        material:SearchMaterial='all',
        selection_filter:Annotated[str,Query(pattern='^(all|new|mistakes|correct|saved)$')]='all',
        page:Annotated[int,Query(ge=1,le=100000)]=1,page_size:Annotated[int,Query(ge=1,le=50)]=20,
        categories=Depends(selected_categories),identity=Depends(profile),s=Depends(learning)):
        if material!='all':require_search_admin(request,s)
        chosen=categories or PreferenceStore(s).read(identity)['categories']
        return SearchStore(s).search(identity,chosen,selection_filter,q,match,sort,page,page_size,material)
    return router
