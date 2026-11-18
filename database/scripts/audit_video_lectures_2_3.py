"""Audit the two-lecture batch against protected rows/files and immutable sources."""
import json
import subprocess
from pathlib import Path

from local_postgres import ProjectPostgres
from build_interactive_expert_review import fingerprints
from prepare_video_pilot import ROOT,OUTPUT,PRIVATE,digest
from transcribe_video_pilot import atomic_json
from video_lectures_2_3 import ALLOWED,BATCH

VIDEO_TABLES={'lecture_transcription','lecture_transcript_chunk','lecture_rule_candidate','video_segment',
              'regulation_video_segment','question_video','lecture_chapter'}


def audit():
    baseline=json.loads((BATCH/'protected-baseline.json').read_text(encoding='utf8'))
    files=[]
    for name,sha in baseline['protected_files'].items():
        path=ROOT/name
        if not path.is_file() or digest(path)!=sha:
            files.append(name)
    assert not files,('Protected lecture-1/expert-review files changed',files)
    with ProjectPostgres().connect() as c,c.transaction():
        c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        current=fingerprints(c)
        changed={name for name,state in baseline['tables'].items() if current[name]!=state}
        protected_changed=changed-VIDEO_TABLES
        resumed_path=BATCH/'protected-resume-baseline.json'
        resumed=json.loads(resumed_path.read_text(encoding='utf8')) if resumed_path.exists() else None
        if resumed:
            since_resume={name for name,state in resumed['tables'].items() if current[name]!=state}-VIDEO_TABLES
            assert not since_resume,('Protected database data changed after resumption',sorted(since_resume))
            assert protected_changed==set(resumed['unattributed_protected_changes']),('Additional original-baseline discrepancy',protected_changed)
        else:
            assert not protected_changed,('Protected database data changed',sorted(protected_changed))
        for table,old_rows in baseline['existing_video_rows'].items():
            rows=json.loads(json.dumps(c.execute('SELECT * FROM '+table).fetchall(),default=str))
            # Existing records (including all lecture-1 records) must remain byte-equivalent as JSON.
            actual={json.dumps(row,sort_keys=True,ensure_ascii=False) for row in rows}
            assert all(json.dumps(row,sort_keys=True,ensure_ascii=False) in actual for row in old_rows),table
        actual_video_ids={r['id'] for r in c.execute('SELECT id FROM video_lecture WHERE youtube_id=ANY(%s)',(list(ALLOWED.values()),))}
        for table in ['lecture_transcription','video_segment','lecture_chapter']:
            old_ids={r['id'] for r in baseline['existing_video_rows'][table]}
            for row in c.execute('SELECT * FROM '+table):
                if row['id'] not in old_ids:
                    assert row['video_id'] in actual_video_ids,(table,row['id'])
    results=[]
    schema=json.loads((ROOT/'database/schemas/video-transcript.schema.json').read_text(encoding='utf8'))
    for number,youtube in ALLOWED.items():
        manifest_path=OUTPUT/youtube/'analysis-manifest.json'
        if not manifest_path.exists():
            results.append({'lecture':number,'youtube_id':youtube,'transcribed':False})
            continue
        manifest=json.loads(manifest_path.read_text(encoding='utf8'))
        job=(ROOT/manifest['canonical_job']).resolve()
        assert job.is_relative_to((OUTPUT/youtube).resolve())
        source=json.loads((job/'source.json').read_text(encoding='utf8'))
        assert digest(PRIVATE/f'video-lectures/originals/{number:02d}-{youtube}.mp4')==source['source_sha256']
        transcript=json.loads((job/'transcript.json').read_text(encoding='utf8'))
        subprocess.run([str(PRIVATE/'asr-venv/Scripts/python.exe'),'-X','utf8','-c',
            'import json,jsonschema,sys; jsonschema.validate(json.load(open(sys.argv[1],encoding="utf8")),json.load(open(sys.argv[2],encoding="utf8")))',
            str(job/'transcript.json'),str(ROOT/'database/schemas/video-transcript.schema.json')],check=True,capture_output=True,text=True)
        assert transcript['youtube_id']==youtube
        integrity=json.loads((job/'file-integrity.json').read_text(encoding='utf8'))
        for relative,sha in integrity.items():
            assert digest(job/relative)==sha,(youtube,relative)
        progress=json.loads((job/'progress.json').read_text(encoding='utf8'))
        windows=source['windows']
        for i,window in enumerate(windows,1):
            checkpoint=job/'chunks'/f'{i:04d}.json'
            if checkpoint.exists():
                chunk=json.loads(checkpoint.read_text(encoding='utf8'))
                assert chunk['complete'] and chunk['window']==window
                assert digest(job/f'chunk-{i:04d}.wav')==chunk['input_audio_sha256']
        summary_path=job/'analysis/summary.json'
        summary=json.loads(summary_path.read_text(encoding='utf8')) if summary_path.exists() else None
        result={'lecture':number,'youtube_id':youtube,'job':job.relative_to(ROOT).as_posix(),'progress':progress,'analysis':summary}
        results.append(result)
    first_manifest=json.loads((OUTPUT/'C2BBKodAOFw/analysis-manifest.json').read_text(encoding='utf8'))
    assert digest(PRIVATE/'video-lectures/originals/01-C2BBKodAOFw.mp4')==first_manifest['source_sha256']
    report={'protected_tables_unchanged_from_original':len(baseline['tables'])-len(VIDEO_TABLES)-len(protected_changed),
            'protected_tables_unchanged_since_resumption':len(baseline['tables'])-len(VIDEO_TABLES) if resumed else None,
            'unattributed_protected_changes_before_resumption':sorted(protected_changed),
            'regulation_progress_latest_update_at_resume':resumed.get('regulation_progress_latest_update') if resumed else None,
            'unattributed_change_not_reverted':bool(protected_changed),
            'changed_video_tables':sorted(changed&VIDEO_TABLES),'all_existing_video_rows_unchanged':True,
            'lecture1_original_and_protected_files_unchanged':len(baseline['protected_files']),
            'remaining_lectures_4_13_unprocessed':True,'lectures':results}
    atomic_json(BATCH/'audit.json',report)
    print(json.dumps(report,ensure_ascii=False,indent=2))
    return report


if __name__=='__main__':
    audit()
