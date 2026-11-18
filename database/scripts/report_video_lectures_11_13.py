"""Refresh a truthful resumable inventory; never writes application data."""
import json
from datetime import datetime,timezone
from prepare_video_pilot import ROOT,OUTPUT,digest
from video_lectures_11_13 import BATCH
from transcribe_video_pilot import atomic_json

def report():
    catalogue=json.loads((OUTPUT/'catalogue.json').read_text(encoding='utf8'))
    from local_postgres import ProjectPostgres
    with ProjectPostgres().connect() as c,c.transaction():
        c.execute('SET TRANSACTION READ ONLY')
        published={r['youtube_id']:r for r in c.execute('''SELECT v.youtube_id,
            (SELECT count(*) FROM video_segment s WHERE s.video_id=v.id AND s.review_status='verified') AS published_fragments,
            (SELECT count(DISTINCT q.question_id) FROM question_video q JOIN video_segment s ON s.id=q.segment_id WHERE s.video_id=v.id AND q.review_status='verified' AND s.review_status='verified') AS published_questions,
            (SELECT count(*) FROM regulation_video_segment m JOIN video_segment s ON s.id=m.segment_id WHERE s.video_id=v.id AND s.review_status='verified') AS published_theory_links
            FROM video_lecture v''')}
        unique_questions=c.execute('''SELECT count(DISTINCT q.question_id) AS n
            FROM question_video q JOIN video_segment s ON s.id=q.segment_id
            JOIN video_lecture v ON v.id=s.video_id
            WHERE v.youtube_id=ANY(%s) AND q.review_status='verified'
                AND s.review_status='verified' ''',
            ([v['youtube_id'] for v in catalogue['lectures']],)).fetchone()['n']
    rows=[]
    for n,lecture in enumerate(catalogue['lectures'],1):
        youtube=lecture['youtube_id'];folder=OUTPUT/youtube;row={'lecture':n,'youtube_id':youtube,'title':lecture['title'],'percent':0}
        pointer=folder/'analysis-manifest.json'
        if pointer.exists():
            m=json.loads(pointer.read_text(encoding='utf8'));job=ROOT/m['canonical_job']
            progress=json.loads((job/'progress.json').read_text(encoding='utf8'))
            transcript=json.loads((job/'transcript.json').read_text(encoding='utf8'))
            row.update(percent=progress['percent'],duration_ms=progress['duration_ms'],segments=len(transcript['segments']),
                words=sum(len(s['words']) for s in transcript['segments']),transcript=str((job/'transcript.txt').relative_to(ROOT)),
                timed_transcript=str((job/'transcript.json').relative_to(ROOT)),source_sha256=m['source_sha256'])
            if (job/'analysis/summary.json').exists():
                row.update(json.loads((job/'analysis/summary.json').read_text(encoding='utf8')))
                fragments=json.loads((job/'analysis/fragments.json').read_text(encoding='utf8'))
                row['candidate_fragments']=sum(f['status']=='candidate' for f in fragments)
                row['verified_theory_links']=sum(len(f['theory_block_ids']) for f in fragments if f['status']=='verified')
                row['youtube_chapters_path']=str((job/'analysis/youtube-chapters.txt').relative_to(ROOT))
        row.update({k:v for k,v in published.get(youtube,{}).items() if k!='youtube_id'})
        row['published']=bool(row.get('published_fragments'))
        rows.append(row)
    data={'updated_at':datetime.now(timezone.utc).isoformat(),'fully_transcribed':sum(r['percent']==100 for r in rows),
        'total':13,'lectures':rows,'no_expert_confirmation_inferred':True}
    data['totals']={key:sum(r.get(key,0) for r in rows) for key in
        ('duration_ms','segments','words','chapters','candidate_fragments','published_fragments','published_theory_links')}
    data['totals']['published_questions_unique']=unique_questions
    atomic_json(BATCH/'current-report.json',data)
    print(json.dumps({'fully_transcribed':data['fully_transcribed'],'last_three':[{'lecture':r['lecture'],'percent':r['percent']} for r in rows[-3:]]}))
    return data

if __name__=='__main__':report()
