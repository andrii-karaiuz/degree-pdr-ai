from enum import Enum


class TestMode(str, Enum):
    practice='practice'
    exam='exam'


def question_view(mode):
    # SQL identifiers come exclusively from this closed mapping.
    return {TestMode.practice:'practice_question',TestMode.exam:'active_question'}[mode]


def option_view(mode):
    return {TestMode.practice:'practice_answer_option',TestMode.exam:'answer_option'}[mode]
