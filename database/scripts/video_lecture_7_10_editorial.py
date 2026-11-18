"""Save explicit editorial decisions after the caller inspected the source evidence."""
import json

from video_lectures_7_10 import OUTPUT,ROOT,identity
from prepare_video_pilot import digest
from transcribe_video_pilot import atomic_json


def save_decisions(number, *, fragments=(), chapters=(), conflicts=(), reviewed_through_ms=None):
    """Persist explicit authored decisions, preserving prior evidence/status."""
    base=OUTPUT/identity(number);path=base/'editorial-plan.json'
    plan=json.loads(path.read_text(encoding='utf8'))
    index=json.loads((base/'staging/rules-index.json').read_text(encoding='utf8'))
    block_ids={b['block_id'] for b in index['blocks']}
    for fid,start,end,title,blocks,basis in fragments:
        if not set(blocks)<=block_ids:raise ValueError('Unknown exact normative block')
        if not any(f.get('id')==fid for f in plan['fragments']):
            plan['fragments'].append({'id':fid,'start_seconds':start,'end_seconds':end,'title':title,
                'summary':title,'theory_block_ids':blocks,'basis':basis,'status':'candidate','question_reviews':{}})
    for start,title,basis in chapters:
        if not any(c['start_seconds']==start for c in plan['chapters']):
            plan['chapters'].append({'start_seconds':start,'title':title,'basis':basis})
    for start,end,blocks,detail in conflicts:
        if not any(c['start_ms']==round(start*1000) for c in plan['conflicts']):
            plan['conflicts'].append({'start_ms':round(start*1000),'end_ms':round(end*1000),
                'theory_block_ids':blocks,'status':'needs_current_condition_review','detail':detail})
    plan['fragments'].sort(key=lambda f:f['start_seconds'])
    plan['chapters'].sort(key=lambda c:c['start_seconds'])
    atomic_json(path,plan)
    if reviewed_through_ms is not None:
        from video_lectures_7_10 import update_progress
        update_progress(number,{'semantic_review_through_ms':reviewed_through_ms})
    return plan


def review_navigation(number, sheet_name, *, note):
    """Explicit review action, never called by transcription or automatic matching."""
    if len(note.strip())<40:raise ValueError('Record actual reviewed content and boundaries')
    base=OUTPUT/identity(number)
    proof=(base/'review-evidence'/f'{sheet_name}.json').resolve()
    if not proof.is_relative_to((base/'review-evidence').resolve()):raise ValueError('Unexpected evidence path')
    frames=json.loads(proof.read_text(encoding='utf8'))
    plan=json.loads((base/'editorial-plan.json').read_text(encoding='utf8'))
    reviewed=[]
    for chapter in plan['chapters']:
        start=chapter['start_seconds']
        selected=[f for f in frames if abs(f['seconds']-start)<.01 or abs(f['seconds']-start-2)<.01]
        if len(selected)!=2:continue
        chapter['status']='verified'
        chapter['review']={'method':'manual','reviewer':'Codex navigation review',
            'independent_expert_confirmation':False,'video_boundaries_checked':True,
            'audio_listened':False,'frames':selected,
            'note':note+' Navigation review only; not independent expert confirmation or human listening. Per-word timing error is unmeasured; practical boundary resolution about 1–2 seconds.'}
        reviewed.append(start)
    if not reviewed:raise ValueError('No chapter boundaries match the explicitly reviewed frames')
    atomic_json(base/'editorial-plan.json',plan)
    return reviewed


def verify_fragment(number, fragment_id, *, audio, sheet, seconds, question_bases, note):
    """Persist a caller's explicit, individual semantic review, with intact evidence."""
    base=OUTPUT/identity(number)
    path=base/'editorial-plan.json';plan=json.loads(path.read_text(encoding='utf8'))
    fragment=next(f for f in plan['fragments'] if f['id']==fragment_id)
    proof=base/'review-evidence/acoustic'/f'{audio}.json'
    evidence=json.loads(proof.read_text(encoding='utf8'))
    assert evidence['segments'] and not evidence['human_listening']
    assert evidence['start_seconds']<=fragment['start_seconds']<fragment['end_seconds']<=evidence['end_seconds']
    frames=json.loads((base/'review-evidence'/f'{sheet}.json').read_text(encoding='utf8'))
    selected=[f for f in frames if f['seconds'] in seconds]
    assert len(selected)>=2
    for frame in selected:assert digest(ROOT/frame['path'])==frame['sha256']
    context={q['id']:q for q in json.loads((base/'question-review-context.json').read_text(encoding='utf8'))}
    for qid,basis in question_bases.items():
        q=context[int(qid)];assert {r['block_id'] for r in q['rules']} & set(fragment['theory_block_ids'])
        fragment['question_reviews'][str(qid)]={'status':'verified','basis':basis,
            'question_and_all_options_read':True,'question_images_checked':True}
    fragment['status']='verified'
    fragment['review']={'method':'manual','reviewer':'Codex semantic and original-frame review',
        'independent_expert_confirmation':False,'video_boundaries_checked':True,'audio_listened':False,
        'frames':selected,'acoustic_crosscheck':{'method':'independent_local_asr_spot_check',
        'path':proof.relative_to(ROOT).as_posix(),'sha256':digest(proof),'human_listening':False},
        'note':note+' Not human listening or independent expert confirmation. Word timing error unmeasured; practical boundary resolution about 1–2 seconds.'}
    atomic_json(path,plan)
