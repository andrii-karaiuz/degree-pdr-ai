"""Local reviewed timestamp editor. No public API permits editing lecture facts."""
import argparse,json
from psycopg.types.json import Jsonb
from local_postgres import ProjectPostgres

def save_segment(conn,*,youtube_id,start,end,section,point,evidence,verified=False,segment_id=None,question=None):
    if not evidence.strip():raise ValueError('Evidence is required')
    if start<0 or (end is not None and end<=start):raise ValueError('Invalid time interval')
    with conn.transaction():
        video=conn.execute('SELECT * FROM video_lecture WHERE youtube_id=%s FOR UPDATE',(youtube_id,)).fetchone()
        if not video:raise ValueError('Unknown lecture')
        if video['duration_seconds'] is not None and (start>=video['duration_seconds'] or end is not None and end>video['duration_seconds']):raise ValueError('Outside video duration')
        blocks=conn.execute('''SELECT b.id FROM regulation_block b JOIN regulation_section s ON s.id=b.section_id
            JOIN regulation_revision r ON r.id=b.revision_id WHERE r.is_current AND s.number=%s AND (b.locator=%s OR b.number=%s)''',(section,point,point)).fetchall()
        if len(blocks)!=1:raise ValueError('Point must resolve to one source block; use its locator when ambiguous')
        block=blocks[0]['id'];qid=None
        if question:
            q=conn.execute('SELECT id FROM practice_question WHERE source_key=%s',(question,)).fetchall()
            if len(q)!=1:raise ValueError('Question must resolve uniquely')
            qid=q[0]['id']
        status='verified' if verified else 'needs_review'
        proof={'method':'manual','note':evidence,'source_url':f'https://www.youtube.com/watch?v={youtube_id}&t={start}s'}
        if segment_id:
            old=conn.execute('SELECT * FROM video_segment WHERE id=%s FOR UPDATE',(segment_id,)).fetchone()
            if not old or old['video_id']!=video['id']:raise ValueError('Segment owner differs')
            conn.execute('''UPDATE video_segment SET start_seconds=%s,end_seconds=%s,review_status=%s,evidence=%s,updated_at=clock_timestamp() WHERE id=%s''',(start,end,status,Jsonb(proof),segment_id))
        else:
            old=conn.execute('SELECT * FROM video_segment WHERE video_id=%s AND start_seconds=%s',(video['id'],start)).fetchone()
            if old:
                if old['end_seconds']!=end or old['review_status']!=status or old['evidence']!=proof:raise ValueError('Different existing segment; edit explicitly by --segment-id')
                segment_id=old['id']
            else:segment_id=conn.execute('''INSERT INTO video_segment(video_id,start_seconds,end_seconds,review_status,evidence)
                VALUES(%s,%s,%s,%s,%s) RETURNING id''',(video['id'],start,end,status,Jsonb(proof))).fetchone()['id']
        conn.execute('INSERT INTO regulation_video_segment(block_id,segment_id) VALUES(%s,%s) ON CONFLICT DO NOTHING',(block,segment_id))
        if qid:
            old=conn.execute('SELECT review_status,evidence FROM regulation_question WHERE question_id=%s AND block_id=%s',(qid,block)).fetchone()
            if old and old!={'review_status':status,'evidence':proof}:raise ValueError('Question reference already has different evidence')
            conn.execute('INSERT INTO regulation_question(question_id,block_id,review_status,evidence) VALUES(%s,%s,%s,%s) ON CONFLICT DO NOTHING',(qid,block,status,Jsonb(proof)))
        return {'segment_id':segment_id,'block_id':block,'question_id':qid,'status':status,'start_seconds':start}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--video',required=True);p.add_argument('--start',type=int,required=True);p.add_argument('--end',type=int)
    p.add_argument('--section',type=int,required=True);p.add_argument('--point',required=True);p.add_argument('--evidence',required=True)
    p.add_argument('--verified',action='store_true',help='Use only after actually watching and confirming this point/time')
    p.add_argument('--segment-id',type=int);p.add_argument('--question');p.add_argument('--apply',action='store_true')
    a=p.parse_args()
    with ProjectPostgres().connect() as c:
        c.execute('SET default_transaction_read_only=off')
        with c.transaction(force_rollback=not a.apply):result=save_segment(c,youtube_id=a.video,start=a.start,end=a.end,section=a.section,point=a.point,evidence=a.evidence,verified=a.verified,segment_id=a.segment_id,question=a.question)
    print(json.dumps({'applied':a.apply,**result}))

if __name__=='__main__':main()
