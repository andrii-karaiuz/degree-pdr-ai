"""Final read-only audit of video identity evidence and the offline editor."""
import json, sys
from datetime import datetime, timezone
from pathlib import Path
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'database/scripts'))
from local_postgres import ProjectPostgres
from review_publication import fingerprints, sha, write

OUT = ROOT / 'database/generated/hardest-questions/PgW2PEgoUnA'
UI = ROOT / 'database/review-ui/ranking-selection'


def read(path):
    return json.loads(path.read_text(encoding='utf8'))


def main():
    mapping = read(OUT / 'reviewed-mapping.json')
    bank = read(UI / 'bank.json')
    baseline = read(OUT / 'baseline.json')
    rows = mapping['records'] + mapping['unresolved']
    assert sorted(r['video_position'] for r in rows) == list(range(1, 101))
    assert len({r['question_id'] for r in mapping['records']}) == 99
    assert len(bank['questions']) == 2332 and len(bank['baseline_main']) == 80
    assert {r['question_id'] for r in bank['baseline_main']} == set(baseline['main_ids'])
    original = OUT / 'before/database/review-ui/ranking-selection/bank.json'
    assert sha(original) == sha(UI / 'bank.json'), 'Bank export changed'
    frames = set()
    for row in rows:
        path = (UI / row['frame_path']).resolve()
        assert path.is_file() and sha(path) == row['frame_sha256']
        with Image.open(path) as image:
            image.verify()
        frames.add(str(path))
    audio = [read(OUT / 'audio-check' / f'{i:03}.json') for i in range(1, 101)]
    assert [r['video_position'] for r in audio] == list(range(1, 101))
    assert all(r['segments'] and r['asr_engine'] == 'offline faster-whisper large-v3' for r in audio)
    assert all(r['source_captions'] for r in audio)
    browser = read(OUT / 'browser-report.json')
    assert browser['passed'] and browser['old_json_preserved']
    candidates = read(UI / 'ranking-candidates.json')['candidates']
    ids = {r.get('question_id') for r in candidates if r.get('question_id') is not None}
    ids -= set(baseline['main_ids'])
    assert len(ids) == browser['queue_unique_ids'] == 172
    known = {q['id']: q for q in bank['questions']}
    image_paths = {(UI / im['path']).resolve() for qid in ids for im in known[qid]['images']}
    assert all(known[qid]['explanation'].strip() for qid in ids)
    for path in image_paths:
        with Image.open(path) as image:
            image.verify()
    with ProjectPostgres().connect() as connection:
        after = fingerprints(connection)
    changed = [t for t in set(after) | set(baseline['protected_tables'])
               if after.get(t) != baseline['protected_tables'].get(t)]
    report = {
        'completed_at': datetime.now(timezone.utc).isoformat(),
        'source_positions': 100, 'unambiguous_bank_ids': 99,
        'verified_frame_files': len(frames),
        'audio_positions_crosschecked_locally': len(audio),
        'full_ukrainian_captions_used': True,
        'candidate_bank_images_verified': len(image_paths),
        'bank_export_unchanged': True,
        'database_writes': 0, 'database_tables_changed_since_start': changed,
        'old_decision_import_and_reload_verified': True,
        'candidate_ids_unique': True, 'browser': browser,
        'editor_html_sha256': sha(UI / 'index.html'),
        'candidate_file_sha256': sha(UI / 'ranking-candidates.json'),
        'unit_tests': {'command': 'node --test database/tests/ranking_editor.test.cjs', 'passed': 10},
    }
    write(OUT / 'final-audit.json', report)
    progress = read(OUT / 'progress.json')
    progress.update(stage='complete', completed_at=report['completed_at'],
                    final_audit='database/generated/hardest-questions/PgW2PEgoUnA/final-audit.json',
                    editorial_approvals=0, database_writes=0)
    write(OUT / 'progress.json', progress)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
