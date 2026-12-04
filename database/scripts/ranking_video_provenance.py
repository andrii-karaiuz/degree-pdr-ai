"""Offline ranking provenance audit only; never imported by the learner API."""
import math,re

def question_sources(c,question):
    if not c.execute("SELECT to_regclass('public.hardest_question_source') AS name").fetchone()['name']:return []
    rows=c.execute('SELECT * FROM hardest_question_source WHERE question_id=%s ORDER BY youtube_id,start_seconds',(question['id'],)).fetchall()
    selected=[{'youtube_id':r['youtube_id'],'title':r['video_title'],'start_seconds':r['start_seconds']}
        for r in rows if r['evidence'].get('question_sha256')==question['sha256'] and r['evidence'].get('mapping_reviewed') is True]
    # Editorial video provenance stays in the immutable approval record. It
    # must not be inserted into the historical seed-only source table.
    if c.execute("SELECT to_regclass('public.hardest_editorial_member') AS name").fetchone()['name']:
        member=c.execute('SELECT question_sha256,evidence FROM hardest_editorial_member WHERE question_id=%s',(question['id'],)).fetchone()
        if member and member['question_sha256']==question['sha256']:
            for source in member['evidence'].get('candidate',{}).get('sources',[]):
                proof=source.get('mapping_review',{});at=source.get('start_seconds');video=source.get('youtube_id','')
                if (not isinstance(video,str) or not re.fullmatch(r'[A-Za-z0-9_-]{11}',video)
                    or type(at) not in (int,float) or not math.isfinite(at) or not 0<=at<86400
                    or proof.get('question_sha256')!=question['sha256'] or proof.get('status')!='verified'
                    or proof.get('method')!='frame_text_and_bank_image_review'
                    or any(proof.get(k) is not True for k in ('question_text_checked','bank_record_checked','image_checked'))):continue
                selected.append({'youtube_id':video,'title':source.get('video_title') or video,'start_seconds':int(at)})
    unique={(s['youtube_id'],s['start_seconds']):s for s in selected}
    return [{'youtube_id':r['youtube_id'],'title':r['title'],'start_seconds':r['start_seconds'],
        'url':f"https://www.youtube.com/watch?v={r['youtube_id']}&t={r['start_seconds']}s",
        'note':'Відеоджерело добірки. Відповідність запитання перевірено; правильність усіх порад автора не засвідчена. Орієнтуйтеся на чинне пояснення вище.'}
        for r in unique.values()]
