"""Scope existing explicit editorial actions to the last three lectures."""
from unittest.mock import patch
import video_lecture_7_10_editorial as editor
import video_lectures_7_10 as previous
from video_lectures_11_13 import identity,update_progress

def save_candidates(number,*,kind,**decisions):
    """Persist authored drafts with an honest absence of an exact PDR block."""
    if kind not in ('vehicle_mechanics','first_aid'):raise ValueError('Unknown review domain')
    plan=save_decisions(number,**decisions)
    for fragment in plan['fragments']:
        if not fragment['theory_block_ids']:
            fragment['non_normative_context']={'kind':kind,'reason':
                'Для цього конкретного технічного або медичного твердження не встановлено точного нормативного блоку ПДР; потрібне окреме першоджерело й перевірка конкретного тесту.'}
    from transcribe_video_pilot import atomic_json
    atomic_json(editor.OUTPUT/identity(number)/'editorial-plan.json',plan)
    return plan

def save_decisions(number,**decisions):
    with patch.object(editor,'identity',identity),patch.object(previous,'update_progress',update_progress):
        return editor.save_decisions(number,**decisions)

def review_navigation(number,sheet_name,**review):
    with patch.object(editor,'identity',identity):
        return editor.review_navigation(number,sheet_name,**review)

def verify_fragment(number,fragment_id,**review):
    with patch.object(editor,'identity',identity):
        return editor.verify_fragment(number,fragment_id,**review)
