from contextlib import asynccontextmanager
from typing import Annotated
import asyncio,logging,math
import time
from urllib.parse import urlsplit
from uuid import UUID
import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool,PoolTimeout,TooManyRequests
from fastapi import FastAPI,Depends,HTTPException,Path,Query,Request,Header
from fastapi.responses import JSONResponse,Response
from fastapi.exceptions import RequestValidationError
from fastapi.exception_handlers import request_validation_exception_handler
from starlette.middleware.trustedhost import TrustedHostMiddleware
from .config import Settings
from .models import Topic,QuestionPage,AnswerRequest,AnswerResult,Health,CategorySummary,RunRequest,SelectionFilter,ExamStartRequest
from .categories import VehicleCategory,category_codes
from .modes import TestMode
from .repository import PostgresRepository,QuestionNotFound,TopicNotFound
from .media import ImageStore,ImageUnavailable,public_images
from .answers import evaluate,InvalidOption,NoopHistory
from .learning import LearningStore,LearningConflict,RunNotFound
from .identity import bootstrap,resolve_profile,authorize_write,has_school_access
from .difficulty import DifficultyRanking
from .exams import ExamStore
from .exam_state import ExamClosed
from .theory import theory_router
from .preferences import preferences_router
from .account_providers import LOCAL_HTTP_HOSTS, validate_local_smtp
from .request_limits import RequestLimits

log=logging.getLogger(__name__)


def get_repository(request:Request):return request.app.state.repository


def selected_categories(categories:Annotated[list[VehicleCategory]|None,Query(max_length=28)]=None):
    return category_codes(categories)


def create_app(settings=None,repository=None,history=None):
    settings=settings or Settings()
    validate_local_smtp(settings)
    if settings.public_mode:
        origin=urlsplit(settings.public_origin)
        valid_origin=(origin.scheme=='https' and origin.hostname and origin.path in ('','/') and
                      not (origin.query or origin.fragment or origin.username or origin.password) and
                      settings.allowed_origins==[settings.public_origin.rstrip('/')])
        if not settings.accounts_enabled or not settings.cookie_secure or not valid_origin:
            raise ValueError('Public mode requires accounts, HTTPS and Secure cookies')
        if any(not secret or len(secret.get_secret_value())<32 for secret in (settings.auth_secret,settings.school_code_secret)):
            raise ValueError('Public mode requires independent authentication and school code secrets')
        if settings.auth_secret==settings.school_code_secret:
            raise ValueError('Authentication and school code secrets must be distinct')
    if settings.admin_alert_email:
        from .account_providers import configured
        if not settings.accounts_enabled or not configured(settings,'email'):
            raise ValueError('Administrator email alerts require accounts and SMTP')
    @asynccontextmanager
    async def lifespan(app):
        pool=None;learning_pool=None
        expiry_stop=asyncio.Event();expiry_task=None
        account_task=None
        async def expire_exams(learning_store):
            while not expiry_stop.is_set():
                try:await asyncio.to_thread(ExamStore(learning_store).expire_due)
                except (psycopg.Error,PoolTimeout,TooManyRequests,RuntimeError) as exc:log.warning('Exam expiry check failed (%s)',type(exc).__name__)
                try:await asyncio.wait_for(expiry_stop.wait(),timeout=2)
                except TimeoutError:pass
        async def maintain_accounts(learning_pool):
            from .account_maintenance import remove_stale_challenges, send_pending_notice
            from .email_auth import cleanup as remove_stale_email_links
            from .notification_delivery import deliver_pending, schedule_reminders
            next_cleanup=0.0
            next_reminders=0.0
            while not expiry_stop.is_set():
                try:
                    if time.monotonic()>=next_cleanup:
                        next_cleanup=time.monotonic()+600
                        await asyncio.to_thread(remove_stale_challenges,learning_pool)
                        if settings.email_auth_mode!='off':
                            await asyncio.to_thread(remove_stale_email_links,learning_pool)
                    if settings.admin_alert_email:
                        await asyncio.to_thread(send_pending_notice,learning_pool,settings)
                except (psycopg.Error,PoolTimeout,TooManyRequests,OSError,ValueError) as exc:
                    log.warning('Account maintenance failed (%s)',type(exc).__name__)
                try:
                    await asyncio.to_thread(deliver_pending,learning_pool)
                    if time.monotonic()>=next_reminders:
                        await asyncio.to_thread(schedule_reminders,learning_pool)
                        next_reminders=time.monotonic()+60
                except (psycopg.Error,PoolTimeout,TooManyRequests,ValueError) as exc:
                    log.warning('Notification delivery failed (%s)',type(exc).__name__)
                try:await asyncio.wait_for(expiry_stop.wait(),timeout=15)
                except TimeoutError:pass
        if repository is None:
            pool=ConnectionPool(kwargs={**settings.connection_kwargs(),'row_factory':dict_row,'autocommit':True},
                min_size=0,max_size=settings.pool_size,timeout=5,max_waiting=16,open=False,
                check=ConnectionPool.check_connection)
            pool.open(wait=False);app.state.repository=PostgresRepository(pool,settings.edition)
        else:app.state.repository=repository
        app.state.images=ImageStore(settings.media_root)
        app.state.history=history if history is not None else NoopHistory()
        # Explicit history injection is reserved for isolated read-only evaluator tests.
        app.state.learning=None
        if repository is None and history is None:
            learning_pool=ConnectionPool(kwargs={**settings.connection_kwargs(write=True),'row_factory':dict_row,'autocommit':True},
                min_size=0,max_size=settings.pool_size,timeout=5,max_waiting=16,open=False,check=ConnectionPool.check_connection)
            learning_pool.open(wait=False);app.state.learning=LearningStore(learning_pool,app.state.repository,settings.edition,settings.analytics_origin,settings.accounts_enabled,
                research_account_ids=settings.research_account_ids)
            expiry_task=asyncio.create_task(expire_exams(app.state.learning))
            if settings.accounts_enabled:
                account_task=asyncio.create_task(maintain_accounts(learning_pool))
        try:yield
        finally:
            expiry_stop.set()
            if expiry_task is not None:await expiry_task
            if account_task is not None:await account_task
            if pool is not None:pool.close()
            if learning_pool is not None:learning_pool.close()

    app=FastAPI(title='ПДР України — API',version='0.1.0',lifespan=lifespan,
        description='Банк ПДР, історія відповідей, статистика та закладки.',
        docs_url=None if settings.public_mode else '/docs',redoc_url=None if settings.public_mode else '/redoc',
        openapi_url=None if settings.public_mode else '/openapi.json')
    app.add_middleware(RequestLimits)
    if settings.public_mode:
        app.add_middleware(TrustedHostMiddleware,allowed_hosts=[origin.hostname],www_redirect=False)

    @app.middleware('http')
    async def response_headers(request,call_next):
        if settings.public_mode and request.url.scheme!='https' and not (
            request.method=='GET' and request.url.path=='/api/health'
        ):
            return JSONResponse(status_code=400,content={'detail':'Для доступу потрібен HTTPS'},
                                headers={'Cache-Control':'no-store'})
        if settings.smtp_local_test and request.url.path.startswith('/api/account') and (
            request.url.hostname not in LOCAL_HTTP_HOSTS or not request.client or request.client.host not in ('127.0.0.1','::1')
        ):
            return JSONResponse(status_code=403,content={'detail':'Тестова пошта доступна на цьому комп’ютері'})
        response=await call_next(request)
        if not (request.url.path.startswith('/api/theory/illustrations/') and response.status_code in (200,304)):
            response.headers['Cache-Control']='no-store'
        response.headers['X-Content-Type-Options']='nosniff'
        if settings.public_mode:
            response.headers['Strict-Transport-Security']='max-age=31536000'
            response.headers['X-Frame-Options']='DENY'
        if request.url.path.startswith('/api/account'):
            response.headers['Referrer-Policy']='no-referrer'
        return response

    async def unavailable(request,exc):
        # Do not put driver exceptions/DSNs/SQL/paths into HTTP responses or logs.
        log.warning('Database request failed (%s)',type(exc).__name__)
        return JSONResponse(status_code=503,content={'detail':'База даних тимчасово недоступна'})
    for error in [psycopg.Error,PoolTimeout,TooManyRequests]:app.add_exception_handler(error,unavailable)

    from .name_moderation import LABELS, NICKNAME_FORMAT, NameInputError

    @app.exception_handler(NameInputError)
    async def invalid_name(request, exc):
        return JSONResponse(status_code=422,content={'detail':str(exc),'fields':exc.fields})

    @app.exception_handler(RequestValidationError)
    async def invalid_input(request,exc):
        if request.url.path in {'/api/account/profile','/api/account/challenge','/api/account/challenge/verify',
                               '/api/account/google/start','/api/account/leaderboard-nickname','/api/account/email/register'}:
            labels={**LABELS,'phone':'Телефон'}
            fields={}
            for error in exc.errors():
                field=str(error['loc'][-1])
                if field in labels:
                    message=str(error.get('ctx',{}).get('error') or {
                        'string_too_long':NICKNAME_FORMAT if field=='nickname' else 'Значення занадто довге',
                        'string_type':'Введіть текстове значення',
                        'missing':'Заповніть поле',
                    }.get(error['type'],'Перевірте значення поля'))
                    fields[field]=message
            if fields:
                return JSONResponse(status_code=422,content={'detail':' '.join(labels[key]+': '+value for key,value in fields.items()),'fields':fields})
        if request.url.path.startswith('/api/account/'):
            return JSONResponse(status_code=422,content={'detail':'Перевірте формат введених даних'})
        return await request_validation_exception_handler(request,exc)

    from .accounts import DeviceLimitReached
    @app.exception_handler(DeviceLimitReached)
    async def denied_device(request,exc):
        from .account_users import record_device_denial
        record_device_denial(request.app.state.learning,exc)
        return JSONResponse(status_code=exc.status_code,content={'detail':exc.detail})

    async def conflict(request,exc):return JSONResponse(status_code=409,content={'detail':str(exc)})
    async def not_found(request,exc):return JSONResponse(status_code=404,content={'detail':'Запис не знайдено'})
    async def invalid_option(request,exc):return JSONResponse(status_code=422,content={'detail':'Варіант відсутній у цьому запитанні'})
    app.add_exception_handler(LearningConflict,conflict)
    app.add_exception_handler(ExamClosed,conflict)
    for error in [RunNotFound,QuestionNotFound]:app.add_exception_handler(error,not_found)
    app.add_exception_handler(InvalidOption,invalid_option)

    def learning(request:Request):
        if request.app.state.learning is None:raise HTTPException(503,'Сховище історії недоступне')
        return request.app.state.learning

    def profile(request:Request,store=Depends(learning)):
        return resolve_profile(request,store)[0]['id']

    def writer(request:Request,csrf_token:Annotated[str|None,Header(alias='X-CSRF-Token')]=None,store=Depends(learning)):
        actor=authorize_write(request,store,settings)
        if actor.get('pilot_alias') and request.url.path in {'/api/me/progress/clear','/api/me/progress/prepare'}:
            raise HTTPException(403,'Історію дослідження можна змінювати лише за його умовами')
        return actor['id']

    app.include_router(theory_router(profile,writer,learning,settings))
    from .explanations import explanation_router
    app.include_router(explanation_router(profile,learning,settings))
    if settings.accounts_enabled:
        from .accounts import account_router
        app.include_router(account_router(learning,settings))
    app.include_router(preferences_router(profile,writer,learning,selected_categories))

    @app.get('/api/session',tags=['Історія'])
    def session(request:Request,response:Response,store=Depends(learning)):
        return bootstrap(request,response,store,settings)

    @app.get('/api/me/topics',tags=['Історія'])
    def personal_topics(categories=Depends(selected_categories),mode:TestMode=TestMode.practice,identity=Depends(profile),store=Depends(learning)):
        return store.topics(identity,categories,mode)

    @app.get('/api/difficult-questions',tags=['Тести'])
    def difficult_questions(request:Request,categories=Depends(selected_categories),identity=Depends(profile),store=Depends(learning),
            view:Annotated[str,Query(pattern='^(current|historical)$')]='current',
            sort:Annotated[str,Query(pattern='^(score|errors|attempts|initial)$')]='score'):
        payload=DifficultyRanking(store.pool,store.repository,store.edition).questions(categories,identity,view,sort)
        payload['items']=public_images(request,payload['items']);return payload

    @app.get('/api/editorial-questions',tags=['Тести'])
    def editorial_questions(request:Request,categories=Depends(selected_categories),identity=Depends(profile),store=Depends(learning),
            sort:Annotated[str,Query(pattern='^(score|errors|attempts|initial)$')]='score'):
        payload=DifficultyRanking(store.pool,store.repository,store.edition).questions(categories,identity,sort=sort,collection='author')
        payload['items']=public_images(request,payload['items']);return payload

    def exam_images(request,payload):
        if payload is not None:payload['questions']=public_images(request,payload['questions'])
        return payload

    @app.get('/api/exams/options',tags=['Іспит'])
    def exam_options(identity=Depends(profile),store=Depends(learning)):return ExamStore(store).options()

    @app.get('/api/exams/current',tags=['Іспит'])
    def current_exam(request:Request,identity=Depends(profile),store=Depends(learning)):return exam_images(request,ExamStore(store).current(identity))

    @app.get('/api/exams/history',tags=['Іспит'])
    def exam_history(identity=Depends(profile),store=Depends(learning)):return ExamStore(store).history(identity)

    @app.post('/api/exams',tags=['Іспит'])
    def start_exam(submission:ExamStartRequest,request:Request,identity=Depends(writer),store=Depends(learning)):
        return exam_images(request,ExamStore(store).start(identity,submission))

    @app.get('/api/exams/{exam_id}',tags=['Іспит'])
    def read_exam(exam_id:UUID,request:Request,identity=Depends(profile),store=Depends(learning)):
        return exam_images(request,ExamStore(store).get(identity,exam_id))

    @app.post('/api/exams/{exam_id}/finish',tags=['Іспит'])
    def finish_exam(exam_id:UUID,request:Request,identity=Depends(writer),store=Depends(learning)):
        return exam_images(request,ExamStore(store).get(identity,exam_id,finish=True))

    @app.get('/api/me/questions',tags=['Історія'])
    def personal_questions(request:Request,selection_filter:SelectionFilter=SelectionFilter.all,
        topic_id:Annotated[int|None,Query(gt=0,le=9223372036854775807)]=None,page:Annotated[int,Query(ge=1,le=1_000_000)]=1,
        page_size:Annotated[int,Query(ge=1,le=100)]=20,categories=Depends(selected_categories),mode:TestMode=TestMode.practice,
        identity=Depends(profile),store=Depends(learning)):
        total,items=store.questions(identity,categories,mode,selection_filter,topic_id,page,page_size)
        return {'items':public_images(request,items),'total':total,'page':page,'page_size':page_size,'total_pages':math.ceil(total/page_size)}

    @app.post('/api/runs',tags=['Історія'])
    def start_run(submission:RunRequest,request:Request,identity=Depends(writer),store=Depends(learning)):
        if submission.search_material!='all':
            from .search import require_search_admin
            require_search_admin(request,store)
        run=store.create_run(identity,submission);run['questions']=public_images(request,run['questions']);return run

    @app.get('/api/runs/{run_id}',tags=['Історія'])
    def get_run(run_id:UUID,request:Request,page:Annotated[int,Query(ge=1,le=100000)]=1,page_size:Annotated[int,Query(ge=1,le=50)]=20,store=Depends(learning)):
        actor=resolve_profile(request,store)[0]
        run=store.run(actor['id'],run_id,page,page_size,review_allowed=has_school_access(actor,store));run['questions']=public_images(request,run['questions']);return run

    @app.post('/api/runs/{run_id}/finish',tags=['Історія'])
    def finish_run(run_id:UUID,request:Request,store=Depends(learning)):
        actor=authorize_write(request,store,settings)
        return store.finish(actor['id'],run_id,review_allowed=has_school_access(actor,store))

    @app.get('/api/me/completed-runs',tags=['Історія'])
    def completed_runs(page:Annotated[int,Query(ge=1,le=100000)]=1,identity=Depends(profile),store=Depends(learning)):
        return store.completed_runs(identity,page,20)

    @app.get('/api/runs/{run_id}/review',tags=['Історія'])
    def completed_review(run_id:UUID,request:Request,page:Annotated[int,Query(ge=1,le=117)]=1,
                         identity=Depends(profile),store=Depends(learning)):
        run=store.completed_review(identity,run_id,page,20)
        run['questions']=public_images(request,run['questions'])
        return run

    @app.put('/api/bookmarks/{question_id}',tags=['Історія'])
    def save_bookmark(question_id:Annotated[int,Path(gt=0,le=9223372036854775807)],categories=Depends(selected_categories),mode:TestMode=TestMode.practice,
        identity=Depends(writer),store=Depends(learning)):return store.bookmark(identity,question_id,True,categories,mode)

    @app.delete('/api/bookmarks/{question_id}',tags=['Історія'])
    def remove_bookmark(question_id:Annotated[int,Path(gt=0,le=9223372036854775807)],categories=Depends(selected_categories),mode:TestMode=TestMode.practice,
        identity=Depends(writer),store=Depends(learning)):return store.bookmark(identity,question_id,False,categories,mode)

    @app.get('/api/me/history',tags=['Історія'])
    def attempt_history(page:Annotated[int,Query(ge=1,le=1_000_000)]=1,page_size:Annotated[int,Query(ge=1,le=100)]=20,
        categories=Depends(selected_categories),mode:TestMode=TestMode.practice,
        identity=Depends(profile),store=Depends(learning)):return store.history(identity,page,page_size,categories,mode)

    @app.get('/api/health',response_model=Health,tags=['Стан'])
    def health(request:Request,repo=Depends(get_repository)):
        try:
            repo.health()
            learning=request.app.state.learning
            if settings.public_mode and learning is not None:
                with learning.pool.connection() as conn:
                    conn.execute('SELECT login_relock FROM learner_account LIMIT 0')
                    conn.execute('SELECT local_password_only FROM study_pilot_participant LIMIT 0')
                    conn.execute('SELECT protocol_version FROM study_pilot_lesson_link LIMIT 0')
        except (psycopg.Error,PoolTimeout,TooManyRequests,RuntimeError):
            return JSONResponse(status_code=503,content={'status':'degraded','database':'unavailable'})
        return Health(status='ok',database='ok')

    @app.get('/api/categories',response_model=list[CategorySummary],tags=['Категорії'])
    def categories(mode:TestMode=TestMode.practice,repo=Depends(get_repository)):return repo.categories(mode)

    @app.get('/api/topics',response_model=list[Topic],tags=['Тести'])
    def topics(mode:TestMode=TestMode.practice,categories=Depends(selected_categories),repo=Depends(get_repository)):return repo.topics(categories,mode)

    @app.get('/api/questions',response_model=QuestionPage,tags=['Тести'])
    def questions(request:Request,topic_id:Annotated[int,Query(gt=0,le=9223372036854775807)],
                  page:Annotated[int,Query(ge=1,le=1_000_000)]=1,
                  page_size:Annotated[int,Query(ge=1,le=100)]=20,mode:TestMode=TestMode.practice,categories=Depends(selected_categories),repo=Depends(get_repository)):
        try:total,items=repo.questions(topic_id,page,page_size,categories,mode)
        except TopicNotFound:raise HTTPException(404,'Тему не знайдено')
        for q in items:
            links=[]
            for asset in q['images']:
                try:request.app.state.images.read(asset)
                except ImageUnavailable:raise HTTPException(503,'Ілюстрація запитання тимчасово недоступна')
                links.append({'id':asset['id'],'ordinal':asset['ordinal'],'url':f'/api/images/{asset["id"]}'})
            q['images']=links
        return {'items':items,'total':total,'page':page,'page_size':page_size,'total_pages':math.ceil(total/page_size)}

    @app.post('/api/answers',response_model=AnswerResult,response_model_exclude_none=True,tags=['Тести'])
    def answer(submission:AnswerRequest,request:Request,mode:TestMode=TestMode.practice,
        csrf_token:Annotated[str|None,Header(alias='X-CSRF-Token')]=None,categories=Depends(selected_categories),repo=Depends(get_repository)):
        if request.app.state.learning is not None:
            store=request.app.state.learning
            actor=authorize_write(request,store,settings)
            return store.answer(actor['id'],submission,categories,mode,review_allowed=has_school_access(actor,store))
        try:return evaluate(repo,request.app.state.history,submission,categories,mode)
        except QuestionNotFound:raise HTTPException(404,'Активне запитання не знайдено')
        except InvalidOption:raise HTTPException(422,'Варіант відсутній у цьому запитанні')

    @app.get('/api/images/{media_id}',response_class=Response,tags=['Зображення'],
             responses={200:{'content':{'image/png':{},'image/jpeg':{},'image/webp':{}}}})
    def image(request:Request,media_id:Annotated[int,Path(gt=0,le=9223372036854775807)],repo=Depends(get_repository)):
        asset=repo.image(media_id)
        if asset is None:raise HTTPException(404,'Зображення не знайдено')
        try:data,kind=request.app.state.images.read(asset)
        except ImageUnavailable:raise HTTPException(404,'Зображення не знайдено')
        return Response(content=data,media_type=kind)

    return app


app=create_app()
