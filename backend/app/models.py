from pydantic import BaseModel,ConfigDict,Field,model_validator
from uuid import UUID
from datetime import datetime
from enum import Enum
from typing import Annotated,Literal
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
    correct_ordinal:int|None=None
    correct_answer:Option|None=None
    history_saved:bool
    run_id:UUID|None=None
    attempt_id:UUID|None=None
    answered_at:datetime|None=None


class Health(BaseModel):
    status:str
    database:str


class SelectionFilter(str,Enum):
    all='all'; mistakes='mistakes'; new='new'; correct='correct'; saved='saved'


class RunType(str,Enum):
    standard='standard'; random='random'; search='search'


class RunRequest(BaseModel):
    model_config=ConfigDict(extra='forbid')
    request_id:UUID
    topic_id:int|None=Field(default=None,gt=0,le=9223372036854775807,strict=True)
    question_ids:list[Annotated[int,Field(gt=0,le=9223372036854775807,strict=True)]]|None=Field(default=None,min_length=1,max_length=2332)
    categories:list[VehicleCategory]=Field(min_length=1,max_length=14)
    selection_filter:SelectionFilter=SelectionFilter.all
    size:int=Field(ge=1,le=2332,strict=True)
    mode:TestMode=TestMode.practice
    run_type:RunType=RunType.standard
    study_source:Literal['topic','random','search','mistakes','saved','difficult','author']|None=None
    search_query:str|None=Field(default=None,max_length=200)
    search_match:Annotated[str,Field(pattern='^(words|phrase)$')]='words'
    search_sort:Annotated[str,Field(pattern='^(relevance|number)$')]='relevance'
    search_material:Literal['all','rules','school_note','video']='all'
    focus_question_id:int|None=Field(default=None,gt=0,le=9223372036854775807,strict=True)

    @model_validator(mode='after')
    def random_scope(self):
        if self.run_type==RunType.random and (self.mode!=TestMode.practice or self.topic_id is not None or self.question_ids is not None or self.selection_filter==SelectionFilter.saved):
            raise ValueError('Random practice uses the category bank and one of all/new/mistakes/correct, without explicit questions or a topic')
        if self.run_type==RunType.search:
            if self.mode!=TestMode.practice or self.topic_id is not None or self.question_ids is not None or self.search_query is None or (self.focus_question_id is not None and self.size!=1):
                raise ValueError('Search practice uses a server-selected result set or one focused result')
        elif self.search_query is not None or self.focus_question_id is not None or self.search_match!='words' or self.search_sort!='relevance' or self.search_material!='all':
            raise ValueError('Search fields require a search session')
        return self


class ExamStartRequest(BaseModel):
    model_config=ConfigDict(extra='forbid')
    request_id:UUID
    category:VehicleCategory
