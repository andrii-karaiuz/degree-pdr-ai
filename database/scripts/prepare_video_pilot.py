"""Read-only lecture inventory and private scaffolding for the FIRST ASR pilot.

No transcription, network requests, database writes or publication. Re-running
preserves every existing draft/review file. Public lecture IDs are stable;
database numeric IDs are inventory facts, never inferred from lecture order.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import math
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PILOT = 'C2BBKodAOFw'
PRIVATE = ROOT / 'database/local-media'
ORIGINALS = PRIVATE / 'video-lectures/originals'
MODEL = PRIVATE / 'asr-models/faster-whisper-large-v3'
OUTPUT = ROOT / 'database/generated/video-transcripts'


def digest(path):
    value = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            value.update(chunk)
    return value.hexdigest()


def write_json(path, value, *, preserve=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    if preserve and path.exists():
        return False
    with path.open('x' if preserve else 'w', encoding='utf8') as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2, default=str)
        stream.write('\n')
    return True


def inventory(conn):
    """Call inside a read-only transaction for one consistent revision."""
    revision = conn.execute('''SELECT id,edition_date,source_sha256,source_url
        FROM regulation_revision WHERE is_current''').fetchall()
    if len(revision) != 1:
        raise ValueError('Expected exactly one current normative revision')
    revision = revision[0]
    videos = conn.execute('''SELECT id,youtube_id,title,duration_seconds,
        metadata_status,embedding_status FROM video_lecture ORDER BY id''').fetchall()
    if len(videos) != 13 or videos[0]['youtube_id'] != PILOT:
        raise ValueError('Lecture inventory changed: review the pilot selection')
    for order, video in enumerate(videos, 1):
        video['order'] = order
        video['original_path'] = (ORIGINALS / f'{order:02d}-{video["youtube_id"]}.mp4').relative_to(ROOT).as_posix()
        video['mappings'] = conn.execute('''SELECT s.number AS section_number,
            m.group_code,m.status FROM lecture_regulation m
            JOIN regulation_section s ON s.id=m.section_id
            WHERE m.video_id=%s AND s.revision_id=%s
            ORDER BY s.number,m.group_code''', (video['id'], revision['id'])).fetchall()
    blocks = conn.execute('''SELECT b.id AS block_id,b.revision_id,b.locator,
        b.number,b.position,b.kind,b.body,b.cells,s.number AS section_number
        FROM regulation_block b JOIN regulation_section s ON s.id=b.section_id
        WHERE b.revision_id=%s AND s.number=1 ORDER BY b.position''', (revision['id'],)).fetchall()
    for block in blocks:
        block['body_sha256'] = hashlib.sha256(block['body'].encode('utf8')).hexdigest()
    counts = {}
    # Fixed table names only. No text, user profiles or question data exported.
    for table in ('lecture_transcription', 'lecture_transcript_chunk',
                  'lecture_rule_candidate', 'video_segment'):
        counts[table] = conn.execute(f'SELECT count(*) AS n FROM {table}').fetchone()['n']
    return {'captured_at': datetime.now(timezone.utc).isoformat(),
            'pilot_youtube_id': PILOT, 'revision': revision,
            'lectures': videos, 'existing_counts': counts}, blocks


def preflight(lecture, *, root=ROOT, model=MODEL):
    original = (root / lecture['original_path']).resolve()
    if not original.is_relative_to((root / 'database/local-media/video-lectures/originals').resolve()):
        raise ValueError('Original must stay in private originals storage')
    tools = {name: str(root / f'database/local-media/tools/ffmpeg/{name}.exe')
             if (root / f'database/local-media/tools/ffmpeg/{name}.exe').is_file()
             else shutil.which(name) for name in ('ffmpeg', 'ffprobe')}
    modules = {name: importlib.util.find_spec(name) is not None
               for name in ('whisper', 'faster_whisper', 'ctranslate2', 'av')}
    asr_python = root / 'database/local-media/asr-venv/Scripts/python.exe'
    if asr_python.is_file():
        checked = subprocess.run([str(asr_python), '-c',
            'import importlib.util,json; print(json.dumps({n:importlib.util.find_spec(n) is not None '
            'for n in ("whisper","faster_whisper","ctranslate2","av")}))'],
            capture_output=True, text=True, check=True, timeout=30)
        modules = json.loads(checked.stdout)
    model_files = {name: (model / name).is_file()
                   for name in ('model.bin', 'config.json', 'tokenizer.json', 'preprocessor_config.json')}
    result = {'checked_at': datetime.now(timezone.utc).isoformat(),
              'python': sys.version, 'asr_python': str(asr_python) if asr_python.is_file() else sys.executable,
              'youtube_id': lecture['youtube_id'],
              'original_path': str(original), 'original_exists': original.is_file(),
              'catalogue_duration_seconds': lecture['duration_seconds'],
              'actual_duration_seconds': None, 'source_sha256': None,
              'tools': tools, 'modules': modules, 'local_model_files': model_files,
              'ffprobe': None, 'blockers': [],
              'transcription_executed': False, 'published': False}
    blockers = result['blockers']
    if not result['original_exists']:
        blockers.append('missing_original_mp4')
    else:
        result['source_sha256'] = digest(original)
        if tools['ffprobe']:
            try:
                process = subprocess.run([tools['ffprobe'], '-v', 'error',
                    '-show_format', '-show_streams', '-of', 'json', str(original)],
                    capture_output=True, text=True, encoding='utf8', check=True, timeout=60)
                probe = json.loads(process.stdout)
                result['ffprobe'] = probe
                duration = float(probe['format']['duration'])
                if not math.isfinite(duration) or duration <= 0:
                    raise ValueError('Non-positive duration')
                result['actual_duration_seconds'] = duration
                audio = [s for s in probe['streams'] if s.get('codec_type') == 'audio']
                if not audio:
                    blockers.append('missing_audio_stream')
                if abs(duration - lecture['duration_seconds']) > 2:
                    blockers.append('source_duration_differs_review_identity_and_timeline')
            except (OSError, ValueError, KeyError, subprocess.SubprocessError):
                blockers.append('ffprobe_failed_or_invalid_media')
    blockers.extend(f'missing_{name}' for name, path in tools.items() if not path)
    if not modules['faster_whisper']:
        blockers.append('missing_faster_whisper')
    if not all(model_files.values()):
        blockers.append('missing_complete_local_model')
    result['preflight_passed'] = not blockers
    result['source_identity_and_av_sync_review'] = 'pending'
    return result


def prepare(catalogue, blocks, check, *, output=OUTPUT):
    lecture = catalogue['lectures'][0]
    if lecture['youtube_id'] != PILOT:
        raise ValueError('Only the first lecture is authorized for the pilot')
    draft = output / PILOT / 'staging'
    # Observations may be refreshed, but ASR and human work are never overwritten.
    write_json(output / 'catalogue.json', catalogue)
    write_json(output / 'preflight.json', check)
    write_json(draft / 'rules-index.json', {'revision': catalogue['revision'], 'blocks': blocks}, preserve=True)
    template = {
        '$schema': '../../../../schemas/video-transcript.schema.json',
        'schema_version': 1, 'status': 'pending', 'published': False,
        'youtube_id': PILOT, 'video_id': lecture['id'],
        'revision': catalogue['revision'],
        'source': {'path': lecture['original_path'], 'sha256': None,
                   'actual_duration_ms': None, 'audio_offset_ms': None,
                   'timeline_identity_status': 'needs_review'},
        'asr': {'engine': 'faster-whisper', 'model': 'large-v3',
                'language': 'uk', 'task': 'transcribe', 'device': 'cpu',
                'compute_type': 'int8', 'word_timestamps': True,
                'model_files_sha256': {}, 'package_versions': {}},
        'segments': [], 'topics': [], 'rule_candidates': [],
        'quality': {'status': 'not_measured', 'sample_minutes': 0,
                    'reference_words': 0, 'wer': None, 'timestamp_samples': 0,
                    'timestamp_mae_ms': None, 'timestamp_p95_ms': None,
                    'reviewer_note': None}}
    write_json(draft / 'transcript.json', template, preserve=True)
    write_json(draft / 'review.json', {'status': 'pending', 'reviewer': None,
        'reviewed_at': None, 'audio_samples': [], 'conflicts': [],
        'approved_topic_ids': [], 'approved_candidate_ids': []}, preserve=True)
    return draft


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--prepare', action='store_true',
                        help='Create private first-lecture templates; preserve existing work')
    args = parser.parse_args()
    from local_postgres import ProjectPostgres
    with ProjectPostgres().connect() as conn:
        with conn.transaction():
            conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
            catalogue, blocks = inventory(conn)
    check = preflight(catalogue['lectures'][0])
    if args.prepare:
        ORIGINALS.mkdir(parents=True, exist_ok=True)
        (PRIVATE / 'asr-models').mkdir(parents=True, exist_ok=True)
        prepare(catalogue, blocks, check)
    print(json.dumps({'lectures': len(catalogue['lectures']), 'pilot': PILOT,
        'section_1_blocks': len(blocks), 'preflight': check,
        'templates_prepared': args.prepare}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
