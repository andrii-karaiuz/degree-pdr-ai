from contextlib import asynccontextmanager
from typing import Annotated
import asyncio,logging,math
from uuid import UUID
import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool,PoolTimeout,TooManyRequests
from fastapi import FastAPI,Depends,HTTPException,Path,Query,Request,Header
from fastapi.responses import JSONResponse,Response
from .config import Settings
from .models import Topic,QuestionPage,AnswerRequest,AnswerResult,Health,CategorySummary,RunRequest,SelectionFilter,ExamStartRequest
from .categories import VehicleCategory,category_codes
from .modes import TestMode
from .repository import PostgresRepository,QuestionNotFound,TopicNotFound
from .media import ImageStore,ImageUnavailable
from .answers import evaluate,InvalidOption,NoopHistory
from .learning import LearningStore,LearningConflict,RunNotFound
from .identity import bootstrap,resolve_profile,authorize_write
from .difficulty import DifficultyRanking
from .exams import ExamStore
from .exam_state import ExamClosed
from .theory import theory_router
from .preferences import preferences_router

log=logging.getLogger(__name__)


def get_repository(request:Request):return request.app.state.repository


def selected_categories(categories:Annotated[list[VehicleCategory]|None,Query(max_length=28)]=None):
    return category_codes(categories)


def public_images(request,items):
    for q in items:
        links=[]
        for asset in q['images']:
            try:request.app.state.images.read(asset)
            except ImageUnavailable:raise HTTPException(503,'Ілюстрація запитання тимчасово недоступна')
            links.append({'id':asset['id'],'ordinal':asset['ordinal'],'url':f'/api/images/{asset["id"]}'})
        q['images']=links
    return items


def create_app(settings=None,repository=None,history=None):
    settings=settings or Settings()
    @asynccontextmanager
    async def lifespan(app):
        pool=None;learning_pool=None
        expiry_stop=asyncio.Event();expiry_task=None
        async def expire_exams(learning_store):
            while not expiry_stop.is_set():
                try:await asyncio.to_thread(ExamStore(learning_store).expire_due)
                except (psycopg.Error,PoolTimeout,TooManyRequests,RuntimeError) as exc:log.warning('Exam expiry check failed (%s)',type(exc).__name__)
                try:await asyncio.wait_for(expiry_stop.wait(),timeout=2)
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
            learning_pool.open(wait=False);app.state.learning=LearningStore(learning_pool,app.state.repository,settings.edition,settings.analytics_origin)
            expiry_task=asyncio.create_task(expire_exams(app.state.learning))
        try:yield
        finally:
            expiry_stop.set()
            if expiry_task is not None:await expiry_task
            if pool is not None:pool.close()
            if learning_pool is not None:learning_pool.close()

    app=FastAPI(title='ПДР України — API',version='0.1.0',lifespan=lifespan,
        description='Банк ПДР, анонімна історія відповідей, статистика та закладки.')

    @app.middleware('http')
    async def response_headers(request,call_next):
        response=await call_next(request)
        if not (request.url.path.startswith('/api/theory/illustrations/') and response.status_code in (200,304)):
            response.headers['Cache-Control']='no-store'
        response.headers['X-Content-Type-Options']='nosniff'
        return response

    async def unavailable(request,exc):
        # Do not put driver exceptions/DSNs/SQL/paths into HTTP responses or logs.
        log.warning('Database request failed (%s)',type(exc).__name__)
        return JSONResponse(status_code=503,content={'detail':'База даних тимчасово недоступна'})
    for error in [psycopg.Error,PoolTimeout,TooManyRequests]:app.add_exception_handler(error,unavailable)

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
        return authorize_write(request,store,settings)['id']

    app.include_router(theory_router(profile,writer,learning))
    from .explanations import explanation_router
    app.include_router(explanation_router(profile,learning))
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
        run=store.create_run(identity,submission);run['questions']=public_images(request,run['questions']);return run

    @app.get('/api/runs/{run_id}',tags=['Історія'])
    def get_run(run_id:UUID,request:Request,page:Annotated[int,Query(ge=1,le=100000)]=1,page_size:Annotated[int,Query(ge=1,le=50)]=20,identity=Depends(profile),store=Depends(learning)):
        run=store.run(identity,run_id,page,page_size);run['questions']=public_images(request,run['questions']);return run

    @app.post('/api/runs/{run_id}/finish',tags=['Історія'])
    def finish_run(run_id:UUID,identity=Depends(writer),store=Depends(learning)):return store.finish(identity,run_id)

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
    def health(repo=Depends(get_repository)):
        try:repo.health()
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
            identity=authorize_write(request,request.app.state.learning,settings)['id']
            return request.app.state.learning.answer(identity,submission,categories,mode)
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
