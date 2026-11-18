"""Explicitly copy a prior offline decisions export; never overwrite the source."""
import argparse,json
from pathlib import Path
from refresh_corrected_key_review import OUT
from transcribe_video_pilot import atomic_json

def migrate(source,target):
    source=Path(source);target=Path(target)
    if target.exists() or source.resolve()==target.resolve():raise ValueError('Choose a new output file')
    original=json.loads(source.read_text(encoding='utf8'));payload=original.get('payload',original)
    if 'payload' in original:
        import hashlib
        expected=hashlib.sha256(json.dumps(payload,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
        if original.get('sha256')!=expected:raise ValueError('Source decisions checksum mismatch; source preserved')
    spec=json.loads((OUT/'review-dataset-migration.json').read_text(encoding='utf8'))
    mappings={spec['previous_dataset_id']:spec['new_dataset_id'],**spec.get('additional_dataset_migrations',{})}
    if payload['dataset_id'] not in mappings:raise ValueError('Unexpected source dataset')
    payload['dataset_id']=mappings[payload['dataset_id']]
    decisions=payload['decisions'];items=decisions.values() if isinstance(decisions,dict) else decisions
    for d in items:
        if d['question_id']==1359:
            if d['question_sha256']!=spec['old_question_sha256']:raise ValueError('Unexpected old question hash')
            d['question_sha256']=spec['new_question_sha256'];d['status']='pending'
            d['notes']+='\nКлюч 33:293 виправлено 3 → 5 за першоджерелом; попередній текст збережено, потрібна повторна перевірка.'
    # Existing UI export envelope uses SHA-256 over canonical payload.
    if 'payload' in original:
        import hashlib
        original['sha256']=hashlib.sha256(json.dumps(payload,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    atomic_json(target,original)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('source');p.add_argument('new_output');a=p.parse_args();migrate(a.source,a.new_output)
