"""Downloadable study content and transactional replay of ordinary practice only."""
import base64
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
from threading import BoundedSemaphore
from typing import Literal
from uuid import UUID

from fastapi import Depends, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import Response
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from .accounts import DEVICE_COOKIE, digest, lock_member
from .android_exam import ExamOperation, prepare_exams, replay_exam
from .android_research import ResearchOperation, prepare_research, replay_research, signed_policy
from .study_pilot import pilot_policy
from .preferences import PreferenceStore, PreferenceWrite
from .answers import InvalidOption
from .categories import VehicleCategory
from .difficulty import DifficultyRanking
from .explanations import ExplanationStore, question_snapshots
from .identity import has_school_access
from .learning import LearningConflict, RunNotFound
from .media import ImageUnavailable
from .models import AnswerRequest, RunRequest
from .personal_review import lock_profile
from .review_evidence import editorial_proof, link_evidence
from .repository import QuestionNotFound
from .theory import TheoryStore


SCHEMA = 1
LEASE_DURATION = timedelta(days=7)


def encode(value):
    return json.dumps(jsonable_encoder(value), sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()


def sign(payload, settings):
    from .account_routes import auth_proof
    body = base64.urlsafe_b64encode(encode(payload)).decode()
    return body + '.' + auth_proof(settings, 'android-offline-v1:' + body)


def decode_lease(token, settings):
    try:
        body, signature = token.split('.', 1)
        from .account_routes import auth_proof
        if not hmac.compare_digest(signature, auth_proof(settings, 'android-offline-v1:' + body)):
            raise ValueError
        value=json.loads(base64.urlsafe_b64decode(body))
        if not isinstance(value,dict):
            raise ValueError
        return value
    except (ValueError, TypeError, KeyError):
        raise HTTPException(403, 'Автономний дозвіл недійсний') from None


def device_lease(token,settings):
    value=decode_lease(token,settings)
    try:
        if value['schema']!=SCHEMA:
            raise ValueError
        UUID(value['owner'])
        UUID(value['device'])
    except (KeyError,ValueError,TypeError):
        raise HTTPException(403,'Потрібен дозвіл довіреного телефона') from None
    return value


def read_lease(token, actor, settings, now, *, organizer=False):
    value = device_lease(token, settings)
    try:
        issued, expires = (datetime.fromisoformat(value[k]) for k in ('issued', 'expires'))
        if (value['schema'] != SCHEMA or value['owner'] != str(actor['id']) or value['device'] != str(actor['device_id'])
                or datetime.fromisoformat(value['trusted_since']) != actor['trusted_since']
                or now < issued or now > expires + timedelta(days=0 if organizer else 30)):
            raise ValueError
    except (ValueError, TypeError, KeyError):
        raise HTTPException(403, 'Автономний дозвіл недійсний для цього акаунта або пристрою') from None
    return value['version'], issued, expires


def release_fingerprint(edition, questions, assets):
    if not questions:
        raise HTTPException(503, 'Банк запитань ще не підготовлено')
    return edition + ':' + hashlib.sha256(encode([questions,assets])).hexdigest()


def question_content(conn, edition):
    rows = conn.execute('''SELECT q.id,coalesce(st.topic_id,q.topic_id) AS topic_id,q.source_key,
        bank_display_text(q.release_id,q.source_key,0,q.body) AS body,
        CASE WHEN sc.scope='common' THEN %s::text[] ELSE ARRAY(SELECT category_code FROM practice_question_category
          WHERE question_id=q.id ORDER BY category_code) END AS categories
        FROM practice_question q JOIN bank_release r ON r.id=q.release_id
        JOIN topic_category_scope sc ON sc.topic_id=q.topic_id
        JOIN source_document d ON d.id=sc.source_document_id AND d.release_id=q.release_id AND d.kind='questions'
        LEFT JOIN question_study_topic st ON st.question_id=q.id
        WHERE r.edition=%s ORDER BY string_to_array(split_part(q.source_key,':',1),'.')::int[],split_part(q.source_key,':',2)::int,q.id''',
        ([c.value for c in VehicleCategory], edition)).fetchall()
    questions = {q['id']: {**q, 'options': [], 'images': []} for q in rows}
    assets = {}
    ids = list(questions)
    for o in conn.execute('''SELECT o.question_id,o.ordinal,o.is_correct,bank_display_text(q.release_id,q.source_key,o.ordinal,o.body) AS body
        FROM practice_answer_option o JOIN practice_question q ON q.id=o.question_id WHERE q.id=ANY(%s) ORDER BY o.ordinal''',(ids,)):
        question = questions[o['question_id']]
        question['options'].append({'body': o['body'], 'ordinal': o['ordinal']})
        if o['is_correct']:
            question['correct_ordinal'] = o['ordinal']
    for m in conn.execute('''SELECT qm.question_id,qm.ordinal,m.id,m.sha256 FROM question_media qm
        JOIN media_asset m ON m.id=qm.media_id AND m.release_id=qm.release_id
        WHERE qm.question_id=ANY(%s) ORDER BY qm.question_id,qm.ordinal,m.id''',(ids,)):
        url = f'/api/account/offline/media/{m["id"]}'
        assets[url] = m['sha256']
        questions[m['question_id']]['images'].append({'id': m['id'], 'ordinal': m['ordinal'], 'url': url})
    return list(questions.values()), assets


class OfflineAnswer(BaseModel):
    model_config = ConfigDict(extra='forbid')
    id: UUID
    question_id: int = Field(gt=0, le=2**63-1)
    ordinal: int = Field(ge=1, le=5)
    recorded_at: AwareDatetime


class OfflineRun(BaseModel):
    model_config = ConfigDict(extra='forbid')
    version: str = Field(min_length=1, max_length=160)
    lease: str = Field(min_length=1, max_length=1800)
    id: UUID
    source: Literal['topic', 'random', 'search', 'mistakes', 'saved', 'difficult', 'author']
    categories: list[VehicleCategory] = Field(min_length=1, max_length=14)
    question_ids: list[int] = Field(min_length=1, max_length=2332)
    started_at: AwareDatetime
    finished_at: AwareDatetime | None = None
    answers: list[OfflineAnswer] = Field(max_length=2332)


class OfflineBookmark(BaseModel):
    model_config = ConfigDict(extra='forbid')
    lease: str = Field(max_length=1800)
    version: str = Field(max_length=160)
    question_id: int = Field(gt=0, le=2**63-1)
    expected: AwareDatetime | None
    expected_revision: int | None = Field(default=None, ge=0, le=2**53-1, strict=True)
    saved: bool


def sync_run(conn, store, actor, body, issued, expires, now):
    start, end = body.started_at, body.finished_at
    if not issued <= start <= min(expires, now) or end is not None and not start <= end <= min(expires, now):
        raise HTTPException(422, 'Час проходження поза строком автономного дозволу')
    known = set(body.question_ids)
    marks = {answer.question_id for answer in body.answers}
    if (len(known) != len(body.question_ids) or any(not 0 < q < 2**63 for q in known) or not marks <= known
            or len(marks) != len(body.answers) or len({a.id for a in body.answers}) != len(body.answers)
            or end and marks != known or any(not start <= a.recorded_at <= (end or min(expires,now)) for a in body.answers)):
        raise HTTPException(422, 'Невідповідний склад або час відповідей')
    owner = actor['id']
    # The marker is bound to the canonical run request, including the source. It
    # prevents replaying an online or pilot run even if a client supplies its ID.
    submission = RunRequest(request_id=body.id, size=len(known), categories=body.categories,
                            question_ids=body.question_ids, study_source=body.source if body.source!='search' else None)
    previous = conn.execute('SELECT id,started_at,finished_at FROM learning_run WHERE profile_id=%s AND request_id=%s',
                            (owner, body.id)).fetchone()
    identity = store.create_run_in(conn, owner, submission)
    if previous and previous['started_at'] != start:
        raise LearningConflict('Початок проходження вже зафіксовано з іншим часом')
    if not previous:
        conn.execute('UPDATE learning_run SET started_at=%s WHERE id=%s',(start,identity))
    for a in body.answers:
        old = conn.execute('SELECT attempt_id,answered_at FROM learning_attempt WHERE run_id=%s AND question_id=%s',
                           (identity,a.question_id)).fetchone()
        if old and (old['attempt_id'] != a.id or old['answered_at'] != a.recorded_at):
            raise LearningConflict('Це запитання вже має іншу збережену відповідь')
        store._answer(conn,owner,AnswerRequest(question_id=a.question_id,selected_ordinal=a.ordinal,run_id=identity,attempt_id=a.id),
                      [],'practice',practice_recorded_at=a.recorded_at)
    if end:
        if previous and previous['finished_at'] and previous['finished_at'] != end:
            raise LearningConflict('Завершення вже зафіксовано з іншим часом')
        conn.execute('UPDATE learning_run SET finished_at=coalesce(finished_at,%s) WHERE id=%s',(end,identity))
    return {'id':str(body.id),'server_run':str(identity),'answers':[str(a.id) for a in body.answers],
            'finished':end is not None,'received_at':now.isoformat()}


def shared_package(store, profile=None, *, with_presentation=True):
    with store.pool.connection() as conn, conn.transaction():
        conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        questions, assets = question_content(conn, store.edition)
        version = release_fingerprint(store.edition, questions, assets)
        snapshots = question_snapshots(conn, [question['id'] for question in questions])
        reviews, editorial, _ = link_evidence(conn, snapshots, snapshots)
        links = [
            {'question_id':identity,'block_id':row['block_id'],'section':row['section_number']}
            for identity, question in sorted(snapshots.items())
            for row in sorted(editorial_proof(question,reviews.get(identity),editorial[identity]),key=lambda row:row['block_id'])
        ]
        theory_assets = conn.execute("""SELECT i.id,i.sha256 FROM regulation_illustration i JOIN regulation_revision r ON r.id=i.revision_id
            WHERE r.is_current AND i.status='approved'""").fetchall()
        has_receipts=bool(conn.execute("SELECT to_regclass('android_offline_receipt') AS name").fetchone()['name'])
        exams=list(prepare_exams(conn,store)) if has_receipts else []
    theory = TheoryStore(store.pool)
    presentation = {'with_presentation':True} if with_presentation else {}
    sections = [theory.section(s['number'], with_video_links=False, with_lectures=False, **presentation)['section']
                for s in theory.catalogue()['sections']]
    media = {i['id']:i['sha256'] for i in theory_assets}
    for block in (b for s in sections for b in s['blocks']):
        for i in block.get('illustrations', []):
            if i['url'] and i['id'] in media:
                assets[i['url']] = media[i['id']]
    ranks = DifficultyRanking(store.pool, store.repository, store.edition)
    collections = {key:[q['id'] for q in ranks.questions([],profile,collection=key)['items']] for key in ('main','author')}
    content = {'questions':questions,'topics':store.repository.topics(tuple(c.value for c in VehicleCategory)),'sections':sections,'links':links,
               'collections':collections,'assets':assets}
    return {'package':hashlib.sha256(encode(content)).hexdigest(),'content':content}, version, exams, has_receipts


def profile_snapshot(conn, store, owner):
    query, args = store.scope(owner, [], 'practice')
    return {
        'progress':conn.execute(query + ' SELECT id,attempt_count,correct_count,mistake_count,latest_correct,latest_answered_at FROM scoped',args).fetchall(),
        'bookmarks':conn.execute('SELECT question_id,created_at FROM learning_bookmark WHERE profile_id=%s',(owner,)).fetchall(),
        'bookmark_revisions':{row['question_id']:row['revision'] for row in conn.execute(
            'SELECT question_id,revision FROM learning_bookmark_revision WHERE profile_id=%s',(owner,))},
        'preferences':PreferenceStore.read_in(conn,owner),
    }


def offline_explanations(conn, questions):
    snapshots = question_snapshots(conn, [question['id'] for question in questions])
    result = {}
    for identity, question in snapshots.items():
        payload = ExplanationStore.reviewed_content(conn, question, None)
        if payload['status'] == 'ready':
            texts = ([payload['external']['explanation_text']] if payload.get('external') else
                     [rule['application_text'] for rule in payload['rules'] if rule['application_text']])
            if texts:
                result[identity] = texts
    return result


def offline_asset_sizes(conn, assets, question_images):
    from .theory_illustrations import TheoryImageStore
    hashes=set(assets.values())
    sizes={}
    for table, images in (('media_asset',question_images),('regulation_illustration',TheoryImageStore())):
        for row in conn.execute(f'SELECT sha256,local_path FROM {table} WHERE sha256=ANY(%s)',(list(hashes-sizes.keys()),)):
            if row['sha256'] in sizes:
                continue
            try:
                sizes[row['sha256']]=images.size(row)
            except ImageUnavailable:
                continue
    if sizes.keys()!=hashes:
        raise HTTPException(503,'Навчальний пакет тимчасово недоступний. Спробуйте пізніше.')
    return sizes


def profile_grant(settings, actor, version, exams, research, trusted_since, now, organizer=None, *, revoked_at=None):
    permit = {'schema':SCHEMA,'owner':str(actor['id']),'device':str(actor['device_id']),'version':version,
              'trusted_since':trusted_since.isoformat(),'issued':now.isoformat(),'expires':(now+LEASE_DURATION).isoformat()}
    if organizer is not None:
        permit['organizer']=str(organizer)
    if revoked_at is not None:
        permit['offline_revoked_at']=revoked_at.isoformat()
    lease=sign(permit,settings)
    pilot=None
    if research:
        claim={**{key:value for key,value in research.items() if key!='questionnaire'},'kind':'pilot','lease_sha256':digest(lease),
               'policy':signed_policy(research['policy']),'behavior_policy':signed_policy(research['behavior_policy']),'tasks':[
            {**task,'review':{k:v for k,v in task['review'].items() if k!='rules'}} if 'review' in task else task
            for task in research['tasks']]}
        pilot={**research,'claim':sign(claim,settings)}
    return {'permit':permit,'lease':lease,'research':pilot,
            'research_terms_pending':bool(actor.get('pilot_alias') and not pilot_policy(settings)),
            'exams':[{**exam,'ticket':sign({**exam,'kind':'exam','lease_sha256':digest(lease)},settings)} for exam in exams]}


PILOT_ROSTER=tuple(f'test{index}' for index in range(1,19))


def install_offline_routes(router, learning, settings, resolve_member, rate_limit):
    preparation_slots = BoundedSemaphore(2)

    def member(request, store, **requirements):
        actor = resolve_member(request, store, **requirements)
        if (settings.public_mode and settings.android_offline_public_rollout == 'allowlist'
                and actor['id'] not in settings.android_offline_account_allowlist):
            raise HTTPException(403, 'Автономне навчання поки недоступне для цього акаунта')
        return actor

    def require_local_research():
        if settings.public_mode:
            raise HTTPException(404,'Синхронізація дослідження доступна на локальному сервері')

    @router.get('/offline/status')
    def status(request:Request, response:Response, store=Depends(learning)):
        member(request, store)
        response.headers['Cache-Control'] = 'private, no-store'
        with store.pool.connection() as conn:
            count=conn.execute('''SELECT count(DISTINCT sha256) AS n FROM (
                SELECT m.sha256 FROM media_asset m JOIN bank_release r ON r.id=m.release_id
                WHERE r.edition=%s AND EXISTS(SELECT 1 FROM question_media qm WHERE qm.media_id=m.id)
                UNION ALL
                SELECT i.sha256 FROM regulation_illustration i JOIN regulation_revision r ON r.id=i.revision_id
                WHERE r.is_current AND i.status='approved') AS assets''',(store.edition,)).fetchone()['n']
        return {'available': True, 'required_bytes':count*350_000+40*1024*1024}

    @router.get('/offline/snapshot')
    def snapshot(request:Request, response:Response, store=Depends(learning)):
        actor = member(request, store)
        response.headers['Cache-Control'] = 'private, no-store'
        with store.pool.connection() as conn, conn.transaction():
            conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
            return {'owner':actor['id'],**profile_snapshot(conn, store, actor['id']),
                    'history':store.completed_runs_in(conn,actor['id'],1,50)}

    @router.post('/offline/prepare')
    def prepare(request:Request, response:Response, store=Depends(learning)):
        actor = member(request, store, write=True, recent=True)
        if not preparation_slots.acquire(blocking=False):
            raise HTTPException(503, 'Підготовка матеріалів зайнята. Спробуйте трохи пізніше.',
                                headers={'Retry-After':'15'})
        try:
            if settings.public_mode or not actor.get('pilot_alias'):
                rate_limit(store, request, 'offline-prepare', str(actor['id']), per_key=6, per_ip=40, seconds=600)
            response.headers['Cache-Control'] = 'private, no-store'
            return prepare_package(request, store, actor)
        finally:
            preparation_slots.release()

    def prepare_package(request, store, actor):
        shared, version, exams, has_receipts = shared_package(
            store, actor['id'], with_presentation=not settings.public_mode)
        explanations = {}
        with store.pool.connection() as conn, conn.transaction():
            conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
            asset_sizes=offline_asset_sizes(conn,shared['content']['assets'],request.app.state.images)
            if not actor.get('pilot_alias') and has_school_access(actor, store):
                explanations = offline_explanations(conn, shared['content']['questions'])
        with store.pool.connection() as conn,conn.transaction():
            lock_profile(conn,actor['id'])
            current=lock_member(conn,request,actor,recent=True)
            trust=conn.execute('SELECT trusted_since FROM account_device WHERE id=%s',(current['device_id'],)).fetchone()
            pilot=conn.execute('SELECT offline_revoked_at FROM study_pilot_participant WHERE account_id=%s', (current['id'],)).fetchone()
            now=datetime.now(timezone.utc)
            research=prepare_research(conn,store,current,settings,now) if (
                not settings.public_mode and has_receipts and current.get('pilot_alias')) else None
            allowed = not current.get('pilot_alias') and has_school_access(current, store)
            return {**shared,**profile_snapshot(conn,store,current['id']),
                'asset_sizes':asset_sizes,
                'history':store.completed_runs_in(conn,current['id'],1,50),
                'explanations':explanations if allowed else {},
                **profile_grant(settings,current,version,exams,research,trust['trusted_since'],now,
                    revoked_at=pilot['offline_revoked_at'] if pilot else None)}

    @router.post('/offline/organizer/prepare')
    def prepare_device(request:Request, store=Depends(learning)):
        require_local_research()
        actor=member(request,store,write=True,admin=True,recent=True)
        if not pilot_policy(settings):
            raise HTTPException(409,'Спочатку опублікуйте умови участі в дослідженні')
        shared,version,exams,has_receipts=shared_package(store)
        if not has_receipts:
            raise HTTPException(409,'Сервер ще не підтримує синхронізацію дослідження')
        with store.pool.connection() as conn:
            rows=conn.execute('''SELECT alias,account_id FROM study_pilot_participant WHERE alias=ANY(%s)''',
                              (list(PILOT_ROSTER),)).fetchall()
        by_alias={row['alias']:row['account_id'] for row in rows}
        if set(by_alias)!=set(PILOT_ROSTER):
            raise HTTPException(409,'Потрібні всі 18 облікових записів дослідження')
        profiles=[]
        for alias in PILOT_ROSTER:
            owner=by_alias[alias]
            with store.pool.connection() as conn,conn.transaction():
                lock_profile(conn,owner)
                current=lock_member(conn,request,actor,owner,admin=True,recent=True)
                row=conn.execute('''SELECT p.admission,p.withdrawn_at,p.offline_revoked_at,a.deleted_at,a.blocked_until,d.trusted_since
                    FROM study_pilot_participant p JOIN learner_account a ON a.id=p.account_id
                    JOIN account_device d ON d.id=%s WHERE p.account_id=%s AND p.alias=%s''',
                    (current['device_id'],owner,alias)).fetchone()
                now=datetime.now(timezone.utc)
                if not row or row['deleted_at'] or row['withdrawn_at'] or row['blocked_until'] and row['blocked_until']>now:
                    profiles.append({'alias':alias,'status':'unavailable'})
                elif row['admission']!='active':
                    profiles.append({'alias':alias,'status':'reserve' if row['admission']=='reserve' else 'unavailable'})
                else:
                    subject={'id':owner,'device_id':current['device_id'],'pilot_alias':alias}
                    research=prepare_research(conn,store,subject,settings,now)
                    profiles.append({'alias':alias,'status':'active','snapshot':{**profile_snapshot(conn,store,owner),
                        **profile_grant(settings,subject,version,exams,research,row['trusted_since'],now,current['id'],
                            revoked_at=row['offline_revoked_at'])}})
        return {**shared,'profiles':profiles}

    @router.get('/offline/media/{media_id}')
    def media(media_id:int, request:Request, store=Depends(learning)):
        member(request, store)
        with store.pool.connection() as conn:
            row = conn.execute('''SELECT m.local_path,m.sha256 FROM media_asset m JOIN bank_release r ON r.id=m.release_id
                WHERE m.id=%s AND r.edition=%s AND EXISTS(SELECT 1 FROM question_media qm JOIN practice_question q
                  ON q.id=qm.question_id WHERE qm.media_id=m.id AND qm.release_id=m.release_id)''',(media_id,store.edition)).fetchone()
        try:
            if not row:
                raise ImageUnavailable()
            data, media_type = request.app.state.images.read(row)
        except ImageUnavailable:
            raise HTTPException(404, 'Ілюстрація недоступна') from None
        return Response(content=data,media_type=media_type)

    def ownership(conn, request, actor, body, organizer):
        if not organizer:
            current = lock_member(conn, request, actor)
            device = conn.execute('SELECT trusted_since FROM account_device WHERE id=%s',(current['device_id'],)).fetchone()
            return {**current,**device}
        require_local_research()
        lease = device_lease(body.lease, settings)
        owner, device = UUID(lease['owner']), UUID(lease['device'])
        current=lock_member(conn, request, actor, owner, admin=True, recent=True)
        if 'organizer' in lease:
            if lease['organizer']!=str(current['id']) or device!=current['device_id']:
                raise HTTPException(403,'Потрібен організатор і телефон, для яких видано автономний дозвіл')
            managed=conn.execute('''SELECT a.id,d.id AS device_id,d.trusted_since FROM learner_account a
                JOIN study_pilot_participant p ON p.account_id=a.id
                JOIN account_device d ON d.id=%s AND d.account_id=%s AND d.slot IS NOT NULL
                WHERE a.id=%s AND a.deleted_at IS NULL AND (a.blocked_until IS NULL OR a.blocked_until<=now())
                AND p.admission='active' AND p.withdrawn_at IS NULL''',(device,current['id'],owner)).fetchone()
            if not managed:
                raise HTTPException(403,'Автономний дозвіл відкликано')
            return managed
        participant = conn.execute('''SELECT a.id,d.id AS device_id,d.trusted_since FROM learner_account a
            JOIN account_device d ON d.account_id=a.id LEFT JOIN study_pilot_participant p ON p.account_id=a.id
            WHERE a.id=%s AND d.id=%s AND d.device_sha256=%s AND d.slot IS NOT NULL
              AND a.deleted_at IS NULL AND (a.blocked_until IS NULL OR a.blocked_until<=now())
              AND (p.account_id IS NULL OR p.admission='active')''', (owner,device,digest(request.cookies[DEVICE_COOKIE]))).fetchone()
        if not participant:
            raise HTTPException(403, 'Автономний дозвіл відкликано або видано для іншого телефона')
        return participant

    def checked(conn, store, request, actor, body, organizer=False):
        profile=UUID(device_lease(body.lease,settings)['owner']) if organizer else actor['id']
        lock_profile(conn,profile)
        owner = ownership(conn,request,actor,body,organizer)
        now = datetime.now(timezone.utc)
        version, issued, expires = read_lease(body.lease, owner, settings, now, organizer=organizer)
        pilot = conn.execute('SELECT offline_revoked_at FROM study_pilot_participant WHERE account_id=%s', (owner['id'],)).fetchone()
        if pilot and pilot['offline_revoked_at'] is not None and issued <= pilot['offline_revoked_at']:
            raise HTTPException(403, 'Попередній автономний дозвіл відкликано. Оновіть профіль.')
        if version != body.version or version != release_fingerprint(store.edition,*question_content(conn,store.edition)):
            raise HTTPException(409, 'Банк запитань змінився. Збережено локальну копію для перевірки')
        return owner, issued, expires, now

    def upload_for(body, request, store, organizer):
        actor = member(request, store, write=True, admin=organizer, recent=organizer)
        try:
            with store.pool.connection() as conn, conn.transaction():
                owner, *times = checked(conn, store, request, actor, body, organizer)
                return sync_run(conn, store, owner, body, *times)
        except (LearningConflict, QuestionNotFound, RunNotFound, InvalidOption):
            raise HTTPException(409, 'Проходження потребує перевірки. Локальні відповіді збережено') from None

    @router.post('/offline/sync/run')
    def upload(body:OfflineRun, request:Request, store=Depends(learning)):
        return upload_for(body, request, store, False)

    @router.post('/offline/organizer/run')
    def upload_from_device(body:OfflineRun, request:Request, store=Depends(learning)):
        return upload_for(body, request, store, True)

    def research_for(body,request,store,organizer):
        require_local_research()
        actor=member(request,store,write=True,admin=organizer,recent=organizer)
        claim=decode_lease(body.claim,settings)
        if claim.get('kind')!='pilot' or claim.get('lease_sha256')!=digest(body.lease):
            raise HTTPException(403,'Пакет дослідження належить іншому дозволу')
        with store.pool.connection() as conn,conn.transaction():
            owner,*times=checked(conn,store,request,actor,body,organizer)
            return replay_research(conn,store,settings,owner['id'],body,claim,*times,encode)

    @router.post('/offline/sync/research')
    def research(body:ResearchOperation,request:Request,store=Depends(learning)):
        return research_for(body,request,store,False)

    @router.post('/offline/organizer/research')
    def research_from_device(body:ResearchOperation,request:Request,store=Depends(learning)):
        return research_for(body,request,store,True)

    def exam_for(body,request,store,organizer):
        actor=member(request,store,write=True,admin=organizer,recent=organizer)
        ticket=decode_lease(body.ticket,settings)
        if ticket.get('kind')!='exam' or ticket.get('lease_sha256')!=digest(body.lease):
            raise HTTPException(403,'Екзаменаційний квиток належить іншому дозволу')
        try:
            with store.pool.connection() as conn,conn.transaction():
                owner,*times=checked(conn,store,request,actor,body,organizer)
                return replay_exam(conn,store,owner['id'],body,ticket,*times,encode)
        except (LearningConflict, QuestionNotFound, RunNotFound, InvalidOption) as error:
            raise HTTPException(409,'Автономний іспит потребує перевірки') from error

    @router.post('/offline/sync/exam')
    def exam(body:ExamOperation,request:Request,store=Depends(learning)):
        return exam_for(body,request,store,False)

    @router.post('/offline/organizer/exam')
    def exam_from_device(body:ExamOperation,request:Request,store=Depends(learning)):
        return exam_for(body,request,store,True)

    def bookmark_for(body, request, store, organizer):
        actor = member(request, store, write=True, admin=organizer, recent=organizer)
        with store.pool.connection() as conn, conn.transaction():
            owner = checked(conn, store, request, actor, body, organizer)[0]['id']
            if not conn.execute('SELECT 1 FROM practice_question q JOIN bank_release r ON r.id=q.release_id WHERE q.id=%s AND r.edition=%s',
                                (body.question_id,store.edition)).fetchone():
                raise HTTPException(409, 'Запитання більше недоступне')
            row = conn.execute('SELECT created_at FROM learning_bookmark WHERE profile_id=%s AND question_id=%s',
                               (owner,body.question_id)).fetchone()
            observed = row['created_at'] if row else None
            def revision():
                state=conn.execute('SELECT revision FROM learning_bookmark_revision WHERE profile_id=%s AND question_id=%s',
                                   (owner,body.question_id)).fetchone()
                return state['revision'] if state else 0

            current_revision=revision()
            if bool(row) == body.saved:
                return {'stamp':observed,'revision':current_revision}
            if body.expected_revision is not None and body.expected_revision!=current_revision:
                return {'stamp':observed,'revision':current_revision,'conflict':True}
            # A legacy app cannot acknowledge having observed a tombstone.
            if body.expected_revision is None and (observed != body.expected or not row and current_revision):
                raise HTTPException(409, 'Закладку змінено на сервері. Перевірте обидва варіанти')
            if body.saved:
                row = conn.execute('INSERT INTO learning_bookmark(profile_id,question_id) VALUES(%s,%s) RETURNING created_at',
                                   (owner,body.question_id)).fetchone()
                return {'stamp':row['created_at'],'revision':revision()}
            conn.execute('DELETE FROM learning_bookmark WHERE profile_id=%s AND question_id=%s',(owner,body.question_id))
            return {'stamp':None,'revision':revision()}

    @router.post('/offline/sync/bookmark')
    def bookmark(body:OfflineBookmark, request:Request, store=Depends(learning)):
        return bookmark_for(body, request, store, False)

    @router.post('/offline/organizer/bookmark')
    def bookmark_from_device(body:OfflineBookmark, request:Request, store=Depends(learning)):
        return bookmark_for(body, request, store, True)

    class OfflinePreferences(BaseModel):
        model_config=ConfigDict(extra='forbid')
        lease:str=Field(max_length=4096)
        version:str=Field(max_length=180)
        preferences:PreferenceWrite

    @router.post('/offline/sync/preferences')
    def preferences(body:OfflinePreferences,request:Request,store=Depends(learning)):
        actor=member(request,store,write=True)
        if body.preferences.expected_revision is None:
            raise HTTPException(422,'Потрібна попередня версія налаштувань')
        try:
            with store.pool.connection() as conn,conn.transaction():
                owner=checked(conn,store,request,actor,body)[0]['id']
                return PreferenceStore.save_in(conn,owner,body.preferences,replay=True)
        except LearningConflict as error:
            raise HTTPException(409,str(error)) from error

    @router.post('/offline/organizer/authorize')
    def organizer_allowed(request:Request, store=Depends(learning)):
        require_local_research()
        member(request, store, write=True, admin=True, recent=True)
        return {'allowed':True}
