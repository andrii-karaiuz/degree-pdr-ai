"""Summarize actual local artifacts and published metadata; never fabricate completion."""
import json
from collections import Counter
from pathlib import Path

from video_lectures_2_3 import ROOT,OUTPUT,BATCH,ALLOWED
from local_postgres import ProjectPostgres
from transcribe_video_pilot import atomic_json,clock


def report():
    results=[]
    for number,youtube in [(1,'C2BBKodAOFw'),*ALLOWED.items()]:
        folder=OUTPUT/youtube
        manifest=json.loads((folder/'analysis-manifest.json').read_text(encoding='utf8'))
        job=ROOT/manifest['canonical_job']
        source=json.loads((job/'source.json').read_text(encoding='utf8'))
        transcript=json.loads((job/'transcript.json').read_text(encoding='utf8'))
        progress=json.loads((job/'progress.json').read_text(encoding='utf8'))
        if progress['percent']!=100:
            raise ValueError('Do not label an unfinished lecture complete')
        analysis=json.loads((job/'analysis/summary.json').read_text(encoding='utf8'))
        fragments=json.loads((job/'analysis/fragments.json').read_text(encoding='utf8'))
        theory=json.loads((job/'analysis/theory-mappings.json').read_text(encoding='utf8'))
        questions=json.loads((job/'analysis/question-mappings.json').read_text(encoding='utf8'))
        quality=json.loads((job/'quality-report.json').read_text(encoding='utf8'))
        duration=source['duration_ms']
        results.append({'order':number,'youtube_id':youtube,'video_id':transcript['video_id'],
            'duration_seconds':duration/1000,'duration_clock':clock(duration),'asr_percent':progress['percent'],
            'segments':len(transcript['segments']),'words':sum(len(s['words']) for s in transcript['segments']),
            'chapters':analysis['chapters'],'fragments':len(fragments),
            'verified_fragments':sum(f['status']=='verified' for f in fragments),
            'candidate_fragments':sum(f['status']=='candidate' for f in fragments),
            'verified_question_links':sum(q['status']=='verified' for q in questions),
            'candidate_question_links':sum(q['status']=='candidate' for q in questions),
            'rejected_question_links':sum(q['status']=='rejected' for q in questions),
            'verified_distinct_questions':len({q['question_id'] for q in questions if q['status']=='verified'}),
            'theory_links':len(theory),'verified_theory_links':sum(t['status']=='verified' for t in theory),
            'candidate_theory_links':sum(t['status']=='candidate' for t in theory),
            'distinct_theory_blocks':len({t['theory_block_id'] for t in theory}),
            'uncertain_asr_segments':progress['uncertain_segments'],'conflicts_or_review_notes':analysis['conflicts'],
            'source_sha256':source['source_sha256'],'job':job.relative_to(ROOT).as_posix(),
            'transcript':(job/'transcript.txt').relative_to(ROOT).as_posix(),
            'timed_transcript':(job/'transcript-timed.txt').relative_to(ROOT).as_posix(),
            'json':(job/'transcript.json').relative_to(ROOT).as_posix(),
            'youtube_chapters':(job/'analysis/youtube-chapters.txt').relative_to(ROOT).as_posix(),
            'quality_report':(job/'quality-report.json').relative_to(ROOT).as_posix(),
            'verified_clips':[{'id':f['id'],'title':f['title'],'start_seconds':f['start_seconds'],
                 'end_seconds':f['end_seconds'],'theory_block_ids':f['theory_block_ids'],
                 'question_ids':[q['question_id'] for q in questions if q['fragment_id']==f['id'] and q['status']=='verified']}
                 for f in fragments if f['status']=='verified']})
        supplement=job/'transcript-with-recovery.json'
        if supplement.exists():
            compiled=json.loads(supplement.read_text(encoding='utf8'))
            results[-1]['gap_recovery']=compiled['compilation']
            results[-1]['transcript_with_recovery']=(job/'transcript-with-recovery.txt').relative_to(ROOT).as_posix()
    with ProjectPostgres().connect() as c,c.transaction():
        c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        ids=[r['video_id'] for r in results]
        total=c.execute('''SELECT count(DISTINCT q.question_id) AS questions FROM question_video q
            JOIN video_segment s ON s.id=q.segment_id WHERE q.review_status='verified' AND s.review_status='verified'
            AND s.video_id=ANY(%s)''',(ids,)).fetchone()['questions']
        for row in results:
            video=c.execute('SELECT title FROM video_lecture WHERE id=%s',(row['video_id'],)).fetchone()
            row['title']=video['title']
            row['published_verified_fragments']=c.execute("SELECT count(*) AS n FROM video_segment WHERE video_id=%s AND review_status='verified'",(row['video_id'],)).fetchone()['n']
            row['published_chapters']=c.execute("SELECT count(*) AS n FROM lecture_chapter WHERE video_id=%s AND review_status='verified'",(row['video_id'],)).fetchone()['n']
            assert row['published_verified_fragments']==row['verified_fragments']
            assert row['published_chapters']==row['chapters']
    totals={k:sum(r[k] for r in results) for k in ['segments','words','chapters','fragments','verified_fragments','candidate_fragments',
        'verified_question_links','candidate_question_links','theory_links','verified_theory_links','candidate_theory_links','duration_seconds']}
    totals['distinct_questions_with_verified_video']=total
    totals['completed_lectures']=3
    totals['catalogue_lectures']=13
    summary={'lectures':results,'totals_first_three':totals,
             'no_independent_expert_confirmation':True,'full_human_listening':False,
             'word_error_rate_measured':False,'reviewed_clip_boundary_resolution_seconds':[1,2]}
    summary['integrity_audit']=json.loads((BATCH/'audit.json').read_text(encoding='utf8'))
    tests=BATCH/'validation/test-results.json'
    if tests.exists():summary['tests']=json.loads(tests.read_text(encoding='utf8'))
    atomic_json(BATCH/'completion-report.json',summary)
    lines=['## Завершені результати','',
        '| Лекція | Фактична тривалість | ASR | Сегменти / слова | Розділи YouTube | Перевірені / кандидатні фрагменти | Запитання з відео | Прив’язки до теорії: перевірені / кандидатні | Зауваження |',
        '| --- | --- | --- | --- | --- | --- | --- | --- | --- |']
    for r in results[1:]:
        lines.append(f"| №{r['order']} · `{r['youtube_id']}` | {r['duration_clock']} ({r['duration_seconds']:.3f} с) | {r['asr_percent']:g}% | {r['segments']} / {r['words']} | {r['chapters']} | {r['verified_fragments']} / {r['candidate_fragments']} | {r['verified_distinct_questions']} | {r['verified_theory_links']} / {r['candidate_theory_links']} | {r['conflicts_or_review_notes']} |")
    for r in results[1:]:
        lines+=['',f"### №{r['order']}. {r['title']}",'',
            f"YouTube: `{r['youtube_id']}`; ID у БД: `{r['video_id']}`. SHA-256 MP4: `{r['source_sha256']}`.",
            f"Первинні сумнівні сегменти ASR: **{r['uncertain_asr_segments']}**. Зауваження й можливі конфлікти: **{r['conflicts_or_review_notes']}**; це не така сама кількість доведених застарілих правил.",'',
            f"- [Повний текст](../{r['transcript']}).",
            f"- [Текст із часом](../{r['timed_transcript']}).",
            f"- [JSON сегментів і слів](../{r['json']}).",
            f"- [youtube-chapters.txt](../{r['youtube_chapters']}).",
            f"- [Якість і прогалини](../{r['quality_report']}).",
            f"- [Сумнівні сегменти ASR](../{r['job']}/uncertain-segments.json).",
            f"- [Фрагменти й докази](../{r['job']}/analysis/fragments.json).",
            f"- [Конфлікти та сумнівні місця](../{r['job']}/analysis/conflicts.json).",'',
            '| Перевірений фрагмент | Секунди | theory_block_id | ID запитань |',
            '| --- | --- | --- | --- |']
        for f in r['verified_clips']:
            lines.append(f"| {f['title']} | {f['start_seconds']}–{f['end_seconds']} | {', '.join(map(str,f['theory_block_ids']))} | {', '.join(map(str,f['question_ids']))} |")
        if r.get('gap_recovery'):
            recovery=r['gap_recovery']
            lines+=['',f"Окреме доповнення: {recovery['recovered_segments']} сегменти, {recovery['recovered_words']} слів із повторного локального medium у порожніх інтервалах первинного ASR. Походження позначено в JSON, первинний текст незмінний.",
                    f"[Текст із доповненням](../{r['transcript_with_recovery']})."]
        if r['order']==3:
            lines+=['', '[Перевірка довгих пауз другим локальним ASR](../database/generated/video-transcripts/1HfA9xoKsVE/gap-review.json). '
                'Надійного додаткового змістовного тексту не відновлено. Чотири перевірки залишено для людського прослуховування; '
                'перекриття 0,66 с на межі 7200 с і 32 слова нульової тривалості позначені у звіті якості.']
    lines+=['','### Сумарно за лекціями 1–3','',
        f"Повністю оброблено ASR **3 із 13** лекцій. У первинних транскриптах — сегментів: **{totals['segments']}**, слів: **{totals['words']}**; розділів YouTube: **{totals['chapters']}**. Усього {totals['duration_seconds']:.3f} с записів.",
        f"Перевірені фрагменти: **{totals['verified_fragments']}**, кандидатні: **{totals['candidate_fragments']}**. Відеопояснення є у **{total} різних запитань**. Перевірених прив’язок до теорії: **{totals['verified_theory_links']}**, кандидатних: **{totals['candidate_theory_links']}**.",
        '','### Перевірки й збереження даних','',
        'Точні журнали: [audit.json](../database/generated/video-transcripts/lectures-2-3/audit.json), '
        '[API](../database/generated/video-transcripts/lectures-2-3/validation/api-checks.json), '
        '[браузер](../database/generated/video-transcripts/lectures-2-3/validation/browser/report.json).',
        'Оригінали обох лекцій повністю декодовано FFmpeg без помилок. Перевірено часові межі, контрольні суми частин і модель/джерело запусків. Відновлення пропускає готові частини.',
        'Цільові frontend/backend-тести, захист до відповіді та під час активного іспиту, production build і чотири ширини браузера перевірено; результати запусків наведені в completion-report.json і progress.json.',
        f"Незмінні від початкового знімка: {summary['integrity_audit']['protected_tables_unchanged_from_original']} захищених таблиць поза відеоданими. Від окремого знімка після відновлення — {summary['integrity_audit']['protected_tables_unchanged_since_resumption']} таблиця. Усі попередні відеозаписи та 429 захищених файлів першої лекції/експертної перевірки збережені. Нові відеозаписи стосуються тільки №2 і №3.",
        'Окрема розбіжність до відновлення: змінився контрольний відбиток `regulation_progress`, залишилося 502 рядки; остання дата оновлення на момент нового знімка — 15.11.2026 17:39:10,668 (Київ). Причину за доступними знімками не встановлено. Чужий прогрес не відновлювався й не переписувався. Усі подальші браузерні API-запити перехоплені в ізольованому контексті; тести БД повністю відкочені.',
        'Код застосунку, банк, ключі, текст ПДР, чинні пояснення, ілюстрації та персональна історія не редагувалися. Commit і push не виконувалися. Лекції №4–13 не оброблялися.','']
    doc=ROOT/'docs/video-lectures-2-3-analysis.md'
    head=doc.read_text(encoding='utf8').split('## Завершені результати')[0].replace('Робочий звіт. Обсяг:','Завершено локальний ASR та часткову змістову перевірку. Обсяг:')
    doc.write_text(head+'\n'.join(lines),encoding='utf8')
    print(json.dumps(summary,ensure_ascii=False,indent=2))


if __name__=='__main__':report()
