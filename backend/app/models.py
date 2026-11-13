from pydantic import BaseModel,ConfigDict,Field
from uuid import UUID
from datetime import datetime
from enum import Enum
from typing import Annotated
from .categories import VehicleCategory
from .modes import TestMode


class Topic(BaseModel):
    id:int
    code:str
    title:str
    question_count:int


class CategorySummary(BaseModel):
    code:str
    topic_count:int
    question_count:int


class Option(BaseModel):
    ordinal:int
    body:str


class ImageLink(BaseModel):
    id:int
    ordinal:int
    url:str


class Question(BaseModel):
    id:int
    topic_id:int
    source_key:str
    body:str
    options:list[Option]
    images:list[ImageLink]


class QuestionPage(BaseModel):
    items:list[Question]
    total:int
    page:int
    page_size:int
    total_pages:int


class AnswerRequest(BaseModel):
    model_config=ConfigDict(extra='forbid')
    question_id:int=Field(gt=0,le=9223372036854775807,strict=True)
    selected_ordinal:int=Field(ge=1,le=5,strict=True)
    elapsed_ms:int|None=Field(default=None,ge=0,le=86_400_000,strict=True)
    run_id:UUID|None=None
    attempt_id:UUID|None=None


class AnswerResult(BaseModel):
    question_id:int
    selected_ordinal:int
    is_correct:bool
    correct_ordinal:int
    correct_answer:Option
    history_saved:bool
    run_id:UUID|None=None
    attempt_id:UUID|None=None
    answered_at:datetime|None=None


class Health(BaseModel):
    status:str
    database:str


class SelectionFilter(str,Enum):
    all='all'; mistakes='mistakes'; new='new'; correct='correct'; saved='saved'


class RunRequest(BaseModel):
    model_config=ConfigDict(extra='forbid')
    request_id:UUID
    topic_id:int|None=Field(default=None,gt=0,le=9223372036854775807,strict=True)
    question_ids:list[Annotated[int,Field(gt=0,le=9223372036854775807,strict=True)]]|None=Field(default=None,min_length=1,max_length=2332)
    categories:list[VehicleCategory]=Field(min_length=1,max_length=14)
    selection_filter:SelectionFilter=SelectionFilter.all
    size:int=Field(ge=1,le=2332,strict=True)
    mode:TestMode=TestMode.practice
