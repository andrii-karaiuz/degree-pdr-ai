"""Answer evaluation and the extension point for authenticated session history."""
from dataclasses import dataclass
from datetime import datetime,timezone
from typing import Protocol
from .models import AnswerRequest,AnswerResult,Option
from .modes import TestMode


class InvalidOption(Exception):pass


@dataclass(frozen=True)
class EvaluatedAttempt:
    release_id:int
    question_id:int
    selected_ordinal:int
    correct_ordinal:int
    elapsed_ms:int|None
    answered_at:datetime


class AnswerHistory(Protocol):
    def record(self,attempt:EvaluatedAttempt)->bool:...


class NoopHistory:
    def record(self,attempt):return False


def evaluate(repository,history:AnswerHistory,submission:AnswerRequest,categories=(),mode=TestMode.practice):
    release_id,options=repository.answer_options(submission.question_id,categories,mode)
    if submission.selected_ordinal not in {o['ordinal'] for o in options}:raise InvalidOption()
    correct=[o for o in options if o['is_correct']]
    if len(correct)!=1:raise RuntimeError('Invalid active question answer cardinality')
    answer=correct[0]
    attempt=EvaluatedAttempt(release_id,submission.question_id,submission.selected_ordinal,answer['ordinal'],
                             submission.elapsed_ms,datetime.now(timezone.utc))
    saved=history.record(attempt)
    return AnswerResult(question_id=submission.question_id,selected_ordinal=submission.selected_ordinal,
        is_correct=submission.selected_ordinal==answer['ordinal'],correct_ordinal=answer['ordinal'],
        correct_answer=Option(ordinal=answer['ordinal'],body=answer['body']),history_saved=saved)
