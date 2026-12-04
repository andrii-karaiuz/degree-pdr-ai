"""Offline training exam tickets using the ordinary exam selector and settlement rules."""
import hashlib
from datetime import timedelta
from typing import Literal
from uuid import UUID, uuid4

from fastapi import HTTPException
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from .android_research import Mark, receipt, save_receipt
from .categories import VehicleCategory
from .exam_groups import MAPPING_VERSION, QUOTAS
from .exam_state import ExamClosed, settle_exam
from .exams import ExamStore
from .models import AnswerRequest


class ExamOperation(BaseModel):
    model_config = ConfigDict(extra='forbid')
    id: UUID
    lease: str = Field(max_length=1800)
    version: str = Field(max_length=160)
    ticket: str = Field(max_length=2200)
    started_at: AwareDatetime
    observed_at: AwareDatetime
    reason: Literal['timeout','third_error','completed','voluntary']
    answers: list[Mark] = Field(max_length=20)


def prepare_exams(conn,store):
    exams=ExamStore(store)
    catalogue=exams.catalogue(conn)
    for category in VehicleCategory:
        groups,_=exams.pools(conn,category.value,catalogue)
        if all(len(groups[group])>=size for group,size in QUOTAS.items()):
            chosen=exams.choose(conn,category.value,catalogue)
            yield {'id':str(uuid4()),'category':category.value,'mapping':MAPPING_VERSION,
                   'questions':[row['id'] for row in chosen]}


def replay_exam(conn,store,owner,body,ticket,issued,expires,now,encode):
    started,ended=body.started_at,body.observed_at
    deadline=started+timedelta(minutes=20)
    ids=ticket['questions']
    if (ticket['id']!=str(body.id) or ticket['mapping']!=MAPPING_VERSION or
            not issued<=started<=ended<=min(now,expires) or deadline>expires):
        raise HTTPException(409,'Дозвіл або час тренувального іспиту змінився')
    times=[a.recorded_at for a in body.answers]
    selected={a.question_id for a in body.answers}
    if (times!=sorted(times) or any(not started<=t<=ended or t>=deadline for t in times)
            or not selected<=set(ids) or len(selected)!=len(body.answers)
            or len({a.id for a in body.answers})!=len(body.answers)):
        raise HTTPException(422,'Некоректні відповіді або час іспиту')
    fingerprint=hashlib.sha256(encode(body.model_dump(exclude={'ticket','lease'}))).hexdigest()
    prior=receipt(conn,owner,body,'exam',fingerprint)
    if prior:
        return {'id':body.id,'saved':True,'received_at':prior['received_at']}
    store.ensure_request_not_cleared(conn,owner,body.id)
    if conn.execute("SELECT 1 FROM exam_attempt WHERE profile_id=%s AND status='active'",(owner,)).fetchone():
        raise HTTPException(409,'На сервері є активний іспит. Автономні дані залишилися в черзі')
    rows=conn.execute('SELECT id,release_id FROM active_question WHERE id=ANY(%s)',(ids,)).fetchall()
    lookup={row['id']:row for row in rows}
    if set(lookup)!=set(ids):
        raise HTTPException(409,'Банк тренувального іспиту змінився')
    run=ExamStore(store).create_in(conn,owner,body.id,fingerprint,ticket['category'],[lookup[q] for q in ids],started_at=started)
    for mark in body.answers:
        answer=AnswerRequest(attempt_id=mark.id,run_id=run,question_id=mark.question_id,selected_ordinal=mark.ordinal)
        result=store._answer(conn,owner,answer,[],'exam',exam_recorded_at=mark.recorded_at)
        if isinstance(result,ExamClosed):
            raise HTTPException(422,'Запис містить відповідь після завершення іспиту')
    snapshot=conn.execute('SELECT * FROM learning_run WHERE id=%s',(run,)).fetchone()
    result=settle_exam(conn,snapshot,now=ended,voluntary=body.reason=='voluntary')
    if result['finish_reason']!=body.reason or result['ended_at']!=ended:
        raise HTTPException(422,'Автономний результат не відповідає правилам іспиту')
    return {'id':body.id,'saved':True,'received_at':save_receipt(conn,owner,body,'exam',fingerprint)}
