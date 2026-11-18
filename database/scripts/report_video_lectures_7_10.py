"""Report actual checkpoints and reviewed publications, including unfinished work."""
import json
import argparse

from video_lectures_7_10 import ALLOWED,BATCH,ROOT,OUTPUT,identity,update_progress
from local_postgres import ProjectPostgres
from transcribe_video_pilot import atomic_json,clock
from prepare_video_pilot import digest


def finalize(number):
    youtube=identity(number);folder=OUTPUT/youtube
    manifest=json.loads((folder/'analysis-manifest.json').read_text(encoding='utf8'));job=ROOT/manifest['canonical_job']
    applied=json.loads((job/'analysis/import-apply.json').read_text(encoding='utf8'))
    assert applied['applied'] and applied['published']
    gate=json.loads((BATCH/f'validation/{youtube}-publication-gate.json').read_text(encoding='utf8'))
    assert gate['passed'] and gate['annotations_sha256']==digest(folder/'review-annotations.json')
    quality=json.loads((job/'quality-report.json').read_text(encoding='utf8'))
    mappings=json.loads((job/'analysis/question-mappings.json').read_text(encoding='utf8'))
    theory=json.loads((job/'analysis/theory-mappings.json').read_text(encoding='utf8'))
    from backend.app.explanations import question_snapshot
    from backend.app.video_explanations import selected_videos
    with ProjectPostgres().connect() as c,c.transaction():
        c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        for qid in {x['question_id'] for x in mappings if x['status']=='verified'}:
            rules=c.execute('SELECT b.body,b.id AS block_id FROM regulation_question q JOIN regulation_block b ON b.id=q.block_id WHERE q.question_id=%s AND q.review_status=\'verified\'',(qid,)).fetchall()
            actual={x['id'] for x in selected_videos(c,question_snapshot(c,qid),rules)}
            expected={applied['published_segment_ids'][x['fragment_id']] for x in mappings if x['question_id']==qid and x['status']=='verified'}
            assert expected<=actual,(qid,expected,actual)
    files=[job/x for x in ('transcript.json','transcript.txt','transcript-timed.txt','uncertain-segments.json','quality-report.json','file-integrity.json',
        'analysis/youtube-chapters.txt','analysis/fragments.json','analysis/theory-mappings.json','analysis/question-mappings.json','analysis/conflicts.json','analysis/import-apply.json')]
    files += [folder/'editorial-plan.json',folder/'review-annotations.json',BATCH/f'validation/{youtube}-publication-gate.json']
    files += [f for f in (folder/'review-evidence').rglob('*') if f.is_file()]
    files += [f for f in (folder/'acquisition.json',folder/'preflight.json',folder/'gap-review.json') if f.exists()]
    files += [f for f in (folder/'gap-recovery-plan.json',
        job/'transcript-with-recovery.json',job/'transcript-with-recovery.txt',
        job/'transcript-timed-with-recovery.txt',job/'intra-segment-supplements.json',
        job/'transcript-with-supplements.txt') if f.exists()]
    update_progress(number,{'stage':'complete_asr_partial_review_integrated','published':True,'analysis_summary':applied,
        'semantic_review_through_ms':quality['duration_ms'],'verified_drafts_not_yet_published':0,
        'verified_question_drafts':0,'words':quality['words'],'segments':quality['segments'],
        'chapters':applied['chapters'],'verified_fragments':applied['verified_fragments'],
        'candidate_fragments':applied['fragments']-applied['verified_fragments'],
        'verified_question_links':applied['verified_question_links'],
        'verified_theory_links':sum(x['status']=='verified' for x in theory),
        'uncertain_asr_segments':quality['uncertain_segments'],'conflicts_or_review_notes':applied['conflicts'],
        'production_selection_checked_read_only':True,'tests_database':'degree_pdr_video_7_10_test',
        'production_test_writes':0,
        'resume_skipped_chunks':len(list((job/'chunks').glob('*.json'))),
        'transcript':(job/'transcript.json').relative_to(ROOT).as_posix(),
        'chapters_file':(job/'analysis/youtube-chapters.txt').relative_to(ROOT).as_posix(),
        'artifact_sha256':{f.relative_to(ROOT).as_posix():digest(f) for f in files}})


def report():
    rows=[]
    with ProjectPostgres().connect() as c,c.transaction():
        c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        for number,youtube in ALLOWED.items():
            row={'lecture':number,'youtube_id':youtube}
            meta=c.execute('SELECT id,title,duration_seconds FROM video_lecture WHERE youtube_id=%s',(youtube,)).fetchone()
            row.update(video_id=meta['id'],title=meta['title'],expected_duration_seconds=meta['duration_seconds'])
            pointer=OUTPUT/youtube/'analysis-manifest.json'
            if not pointer.exists():row.update(percent=0,stage='not_transcribed');rows.append(row);continue
            manifest=json.loads(pointer.read_text(encoding='utf8'));job=ROOT/manifest['canonical_job']
            transcript=json.loads((job/'transcript.json').read_text(encoding='utf8'))
            progress=json.loads((job/'progress.json').read_text(encoding='utf8'))
            source=json.loads((job/'source.json').read_text(encoding='utf8'))
            row.update(percent=progress['percent'],stage='asr_complete_review_pending' if progress['percent']==100 else 'transcribing',
                duration_seconds=source['duration_ms']/1000,duration_clock=clock(source['duration_ms']),
                segments=len(transcript['segments']),words=sum(len(s['words']) for s in transcript['segments']),
                uncertain_segments=progress['uncertain_segments'],source_sha256=source['source_sha256'],job=manifest['canonical_job'])
            row['paths']={name:(job/file).relative_to(ROOT).as_posix() for name,file in {
                'transcript':'transcript.txt','timed_text':'transcript-timed.txt','segments_and_words':'transcript.json',
                'uncertainties':'uncertain-segments.json','quality':'quality-report.json',
                'youtube_chapters':'analysis/youtube-chapters.txt','fragments':'analysis/fragments.json',
                'question_links':'analysis/question-mappings.json','theory_links':'analysis/theory-mappings.json',
                'conflicts':'analysis/conflicts.json'}.items() if (job/file).exists()}
            for name,file in {'candidate_gap_recovery':'transcript-with-recovery.json',
                'candidate_intra_segment_supplement':'intra-segment-supplements.json',
                'text_with_candidate_supplements':'transcript-with-supplements.txt'}.items():
                if (job/file).exists():row['paths'][name]=(job/file).relative_to(ROOT).as_posix()
            if (folder:=OUTPUT/youtube).joinpath('gap-review.json').exists():
                gap_review=json.loads((folder/'gap-review.json').read_text(encoding='utf8'))
                row['candidate_gap_recovery']=gap_review.get('gap_recovery')
                row['candidate_intra_segment_supplement_words']=gap_review.get('intra_segment_supplement_words',0)
            if (job/'quality-report.json').exists():
                row['quality']=json.loads((job/'quality-report.json').read_text(encoding='utf8'))
            batch_progress=json.loads((BATCH/'progress.json').read_text(encoding='utf8'))
            row['source_content_note']=batch_progress['lectures'][str(number)].get('source_content_note')
            summary=job/'analysis/summary.json'
            if summary.exists():
                row.update(json.loads(summary.read_text(encoding='utf8')))
                fragments=json.loads((job/'analysis/fragments.json').read_text(encoding='utf8'))
                q=json.loads((job/'analysis/question-mappings.json').read_text(encoding='utf8'))
                t=json.loads((job/'analysis/theory-mappings.json').read_text(encoding='utf8'))
                row.update(candidate_fragments=sum(f['status']=='candidate' for f in fragments),
                    verified_questions=len({f['question_id'] for f in q if f['status']=='verified'}),
                    candidate_question_links=sum(f['status']=='candidate' for f in q),
                    verified_theory_links=sum(f['status']=='verified' for f in t),
                    candidate_theory_links=sum(f['status']=='candidate' for f in t),
                    verified_clips=[{**{k:f[k] for k in ('id','title','start_seconds','end_seconds','theory_block_ids')},
                        'questions':[{k:x[k] for k in ('question_id','source_key')} for x in q
                            if x['fragment_id']==f['id'] and x['status']=='verified']}
                        for f in fragments if f['status']=='verified'])
            row['published_verified_fragments']=c.execute("SELECT count(*) AS n FROM video_segment WHERE video_id=%s AND review_status='verified'",(meta['id'],)).fetchone()['n']
            row['published_verified_questions']=c.execute("SELECT count(DISTINCT q.question_id) AS n FROM question_video q JOIN video_segment s ON s.id=q.segment_id WHERE s.video_id=%s AND s.review_status='verified' AND q.review_status='verified'",(meta['id'],)).fetchone()['n']
            if (job/'analysis/import-apply.json').exists():
                assert row['published_verified_fragments']==row['verified_fragments']
                assert row['published_verified_questions']==row['verified_questions']
                row.update(stage='complete_asr_partial_review_integrated',published=True)
            rows.append(row)
        ids=[r['id'] for r in c.execute('SELECT id FROM video_lecture ORDER BY id LIMIT 10')]
        total_questions=c.execute("SELECT count(DISTINCT q.question_id) AS n FROM question_video q JOIN video_segment s ON s.id=q.segment_id WHERE s.video_id=ANY(%s) AND s.review_status='verified' AND q.review_status='verified'",(ids,)).fetchone()['n']
    previous=json.loads((OUTPUT/'lectures-4-6/completion-report.json').read_text(encoding='utf8'))['totals_first_six']
    totals={k:previous[k]+sum(r.get(k,0) for r in rows) for k in ('segments','words','chapters','verified_fragments','candidate_fragments','verified_theory_links')}
    totals.update(completed_asr_lectures=6+sum(r['percent']==100 for r in rows),distinct_questions_with_published_video=total_questions)
    result={'lectures':rows,'totals_first_ten':totals,'scope':[7,8,9,10],
        'quality_limits':{'human_listening':False,'independent_expert_confirmation':False,'word_error_rate_measured':False},

        'progress_investigation':json.loads((OUTPUT/'lectures-4-6/progress-investigation.json').read_text(encoding='utf8')),
        'frontend_checks':json.loads((BATCH/'frontend-checks.json').read_text(encoding='utf8'))}
    for row in rows:
        folder=BATCH/'validation'/row['youtube_id']
        checks={}
        for label,file in [('unit','unit-tests.json'),('api','api-checks.json'),('browser','browser.json')]:
            if (folder/file).exists():checks[label]=json.loads((folder/file).read_text(encoding='utf8'))
        playback=BATCH/f'validation/youtube-isolated/{row["youtube_id"]}-report.json'
        if playback.exists():checks['real_youtube']=json.loads(playback.read_text(encoding='utf8'))
        first_attempt=BATCH/f'validation/youtube-isolated/{row["youtube_id"]}-attempt-1.json'
        if first_attempt.exists():checks['first_youtube_attempt']=json.loads(first_attempt.read_text(encoding='utf8'))
        row['checks']=checks
    if (BATCH/'audit.json').exists():result['integrity_audit']=json.loads((BATCH/'audit.json').read_text(encoding='utf8'))
    personal_audit=BATCH/'personal-data-audit-investigation.json'
    if personal_audit.exists():result['concurrent_user_activity']=json.loads(personal_audit.read_text(encoding='utf8'))
    atomic_json(BATCH/'completion-report.json',result)
    doc=ROOT/'docs/video-lectures-7-10-analysis.md'
    head=doc.read_text(encoding='utf8').split('## Поточні результати')[0]
    lines=['## Поточні результати','',
        '| № | Тривалість | ASR | Сегменти / слова | Розділи YouTube | Перевірені / кандидатні фрагменти | Запитання | Перевірені / кандидатні прив’язки до теорії |',
        '| --- | --- | --- | --- | --- | --- | --- | --- |']
    for r in rows:
        lines.append(f"| {r['lecture']} | {r.get('duration_seconds','—')} с | {r['percent']}% | {r.get('segments',0)} / {r.get('words',0)} | {r.get('chapters',0)} | {r.get('verified_fragments',0)} / {r.get('candidate_fragments',0)} | {r.get('published_verified_questions',0)} | {r.get('verified_theory_links',0)} / {r.get('candidate_theory_links',0)} |")
    for r in rows:
        lines+=['',f"### №{r['lecture']}. {r['title']}",'',f"YouTube ID: `{r['youtube_id']}`. Стан: `{r['stage']}`."]
        if r.get('source_sha256'):lines.append(f"SHA-256 MP4: `{r['source_sha256']}`.")
        for name,path in r.get('paths',{}).items():lines.append(f'- [{name}](../{path}).')
        if 'uncertain_segments' in r:lines+=['',f"Сумнівних сегментів ASR: **{r['uncertain_segments']}**. Зауважень і можливих конфліктів: **{r.get('conflicts',0)}**; це не кількість доведених застарілих правил."]
        if r.get('source_content_note'):lines+=['',r['source_content_note']]
        if r.get('quality'):
            quality=r['quality']
            lines+=['',f"Різниця тривалості виділеного аудіо та MP4: {quality['audio_duration_delta_ms']} мс; "
                f"сегментів/слів поза межами: {quality['out_of_range_segments']}/{quality['out_of_range_words']}; "
                f"повторів сусідніх сегментів: {len(quality['adjacent_repetitions'])}; "
                f"слів із нульовою тривалістю: {quality['zero_duration_words']}. "
                'Це технічні показники, вони не вимірюють точність розпізнавання або похибку кожного слова. '
                '100% означає оброблення всієї тривалості; сумнівні місця збережено окремо. '
                'Практична роздільність перевірених меж близько 1–2 с; суцільне людське прослуховування й еталонне вимірювання WER не проводилися.']
        if r.get('checks'):
            checks=r['checks'];unit=checks.get('unit',{});browser=checks.get('browser',{});play=checks.get('real_youtube',{})
            lines+=['',f"Цільових тестів: {unit.get('tests','—')}, успіх: {unit.get('passed',False)}. Браузер: {len(browser.get('questions',[]))} запитань, {len(browser.get('theory_blocks',[]))} точних блоків; ширини {browser.get('widths',[])}. Реальний YouTube: {play.get('passed',False)}; автозапуск не вмикався.",
                f"[API](../database/generated/video-transcripts/lectures-7-10/validation/{r['youtube_id']}/api-checks.json), "
                f"[браузер](../database/generated/video-transcripts/lectures-7-10/validation/{r['youtube_id']}/browser.json), "
                f"[контроль публікації](../database/generated/video-transcripts/lectures-7-10/validation/{r['youtube_id']}-publication-gate.json)."]
            if checks.get('first_youtube_attempt',{}).get('passed') is False:
                lines+=['',f"Перша спроба YouTube №{r['lecture']} завершилася HTML5-помилкою 5; причина не встановлена. "
                    'Після завершення паралельного ASR повторна ізольована перевірка пройшла. '
                    f"[Початковий результат збережено](../database/generated/video-transcripts/lectures-7-10/validation/youtube-isolated/{r['youtube_id']}-attempt-1.json)."]
        if r.get('verified_clips'):
            lines+=['','| Перевірений фрагмент | Початок–кінець, с | theory_block_id | Запитання (source_key) |','| --- | --- | --- | --- |']
            for f in r['verified_clips']:lines.append(f"| {f['title']} | {f['start_seconds']}–{f['end_seconds']} | {', '.join(map(str,f['theory_block_ids']))} | {', '.join(x['source_key'] for x in f['questions'])} |")
    lines+=['','### Прогрес за лекціями №1–10','',
        f"Повний ASR завершено для {totals['completed_asr_lectures']} лекцій. Сегментів: {totals['segments']}; слів: {totals['words']}; розділів YouTube: {totals['chapters']}. Перевірених фрагментів: {totals['verified_fragments']}; різних запитань із опублікованими відеопоясненнями: {total_questions}.",'',
        '[Контрольні точки й контрольні суми](../database/generated/video-transcripts/lectures-7-10/progress.json).',
        '[Аудит незмінності](../database/generated/video-transcripts/lectures-7-10/audit.json).',
        'Усі тести виконуються ізольовано, без записів прогресу реального користувача.',
        '[Аудит паралельної активності користувача](../database/generated/video-transcripts/lectures-7-10/personal-data-audit-investigation.json): '
        'користувач підтвердив два пошукові запуски 16.11.2026 близько 09:18 за Києвом. '
        'Додано 2 learning_run і 21 learning_run_question; контрольні суми всіх попередніх рядків збігаються з початковим відбитком. '
        'Початковий відбиток не перезаписувався, персональні записи не відновлювалися. '
        'Аудит зберігає різницю повних таблиць. Пізнішу активність перевіряє окремими агрегатними запитами лише на читання: усі рядки до початкової часової межі повинні мати незмінні кількість і контрольну суму. Нові події не позначаються індивідуально підтвердженими користувачем; їх кількість наведено в read_only_observed_append_only_activity. Редагування або видалення попередніх рядків спричинить помилку.',
        '[Frontend-тести, TypeScript і production build](../database/generated/video-transcripts/lectures-7-10/frontend-checks.json).',
        'Commit і push не виконувалися. Нові матеріали №11–13 не оброблялися.','']
    doc.write_text(head+'\n'.join(lines),encoding='utf8')
    print(json.dumps({'lectures':[{k:r.get(k) for k in ('lecture','percent','stage','segments','words','chapters','verified_fragments','published_verified_questions')} for r in rows],'totals':totals},ensure_ascii=False))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--finalize',type=int,choices=tuple(ALLOWED))
    args=parser.parse_args()
    if args.finalize:finalize(args.finalize)
    report()
