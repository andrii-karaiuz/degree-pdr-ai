"""Real API guards with a synthetic profile inside one fully rolled-back transaction."""
import json
from contextlib import nullcontext
from types import SimpleNamespace
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

from video_lectures_2_3 import ROOT,BATCH,ALLOWED
from local_postgres import ProjectPostgres
from transcribe_video_pilot import atomic_json
from backend.app.explanations import explanation_router,text_sha,question_snapshot
from backend.app.theory import theory_router,TheoryStore


def check():
    fixtures={'questions':[],'videos':{},'sections':{}}
    report={'before_answer_denied':[],'after_answer_verified':[],'during_exam_denied':[]}
    with ProjectPostgres().connect() as c:
        c.execute('SET default_transaction_read_only=off')
        with c.transaction(force_rollback=True):
            rows=c.execute('''SELECT q.question_id,s.id AS segment_id,s.video_id,s.start_seconds,s.end_seconds
                FROM question_video q JOIN video_segment s ON s.id=q.segment_id JOIN video_lecture v ON v.id=s.video_id
                WHERE v.youtube_id=ANY(%s) AND q.review_status='verified' AND s.review_status='verified'
                ORDER BY q.question_id,s.id''',(list(ALLOWED.values()),)).fetchall()
            if not rows:
                raise ValueError('No reviewed publications for lectures 2/3 yet')
            qids=sorted({r['question_id'] for r in rows})
            batch_video_ids=sorted({r['video_id'] for r in rows})
            profile,run=uuid4(),uuid4()
            token='SYNTHETIC-LECTURES-2-3-'+str(profile)
            release=c.execute('SELECT release_id FROM practice_question WHERE id=%s',(qids[0],)).fetchone()['release_id']
            c.execute("INSERT INTO anonymous_profile(id,token_sha256,expires_at) VALUES(%s,%s,now()+interval '1 day')",(profile,text_sha(token)))
            c.execute('''INSERT INTO learning_run(id,profile_id,request_id,request_sha256,release_id,
                mode,category_codes,selection_filter,analytics_origin)
                VALUES(%s,%s,%s,%s,%s,'practice',ARRAY['B'],'all','test')''',(run,profile,uuid4(),'0'*64,release))
            for position,qid in enumerate(qids,1):
                c.execute('INSERT INTO learning_run_question(run_id,position,question_id) VALUES(%s,%s,%s)',(run,position,qid))
            pool=SimpleNamespace(connection=lambda:nullcontext(c))
            learning=SimpleNamespace(pool=pool)
            app=FastAPI()
            app.include_router(explanation_router(lambda:profile,lambda:learning))
            app.include_router(theory_router(lambda:profile,lambda:profile,lambda:learning))
            with TestClient(app,cookies={'pdr_anonymous':token}) as client:
                fixtures['catalogue']=client.get('/api/theory').json()
                fixtures['lectures']=client.get('/api/theory/videos').json()
                fixtures['run_id']=str(run)
                for qid in qids:
                    url=f'/api/runs/{run}/questions/{qid}/explanation'
                    assert client.get(url).status_code==403
                    report['before_answer_denied'].append(qid)
                    q=question_snapshot(c,qid)
                    correct=next(o['ordinal'] for o in q['options'] if o['is_correct'])
                    c.execute('''INSERT INTO learning_attempt(profile_id,attempt_id,run_id,question_id,selected_ordinal,correct_ordinal)
                        VALUES(%s,%s,%s,%s,%s,%s)''',(profile,uuid4(),run,qid,correct,correct))
                    response=client.get(url)
                    assert response.status_code==200
                    payload=response.json()
                    expected={r['segment_id'] for r in rows if r['question_id']==qid}
                    assert expected <= {v['id'] for v in payload.get('videos',[])},q['source_key']
                    assert payload['status']=='ready'
                    public={k:q[k] for k in ['id','source_key','body']}
                    public['options']=[{k:o[k] for k in ['ordinal','body']} for o in q['options']]
                    public['topic_id']=c.execute('SELECT topic_id FROM practice_question WHERE id=%s',(qid,)).fetchone()['topic_id']
                    images=c.execute('''SELECT a.id,a.local_path,a.sha256,m.ordinal FROM question_media m
                        JOIN media_asset a ON a.id=m.media_id WHERE m.question_id=%s ORDER BY m.ordinal''',(qid,)).fetchall()
                    # Match main.public_images and the frontend's safeImageUrl.
                    public['images']=[{'id':im['id'],'ordinal':im['ordinal'],'url':f'/api/images/{im["id"]}'} for im in images]
                    fixtures['questions'].append({'question':public,'correct_ordinal':correct,'explanation':payload,'image_files':images})
                    report['after_answer_verified'].append({'question_id':qid,'source_key':q['source_key'],'segments':sorted(expected)})
                for row in rows:
                    vid=row['video_id']
                    response=client.get(f'/api/theory/videos/{vid}?start={row["start_seconds"]}&end={row["end_seconds"]}')
                    assert response.status_code==200
                    fixtures['videos'][str(vid)]=response.json()
                control=c.execute('''SELECT DISTINCT q.question_id FROM regulation_question q
                    JOIN question_rule_review r ON r.question_id=q.question_id AND r.revision_id=q.revision_id
                    WHERE q.review_status='verified' AND r.status='verified' AND q.question_id<>ALL(%s)
                    AND q.block_id IN (SELECT m.block_id FROM regulation_video_segment m
                        JOIN video_segment s ON s.id=m.segment_id WHERE s.video_id=ANY(%s))
                    ORDER BY q.question_id LIMIT 1''',(qids,batch_video_ids)).fetchone()
                if control:
                    cqid=control['question_id']
                    c.execute('INSERT INTO learning_run_question(run_id,position,question_id) VALUES(%s,%s,%s)',(run,len(qids)+1,cqid))
                    correct=c.execute('SELECT ordinal FROM practice_answer_option WHERE question_id=%s AND is_correct',(cqid,)).fetchone()['ordinal']
                    c.execute('''INSERT INTO learning_attempt(profile_id,attempt_id,run_id,question_id,selected_ordinal,correct_ordinal)
                        VALUES(%s,%s,%s,%s,%s,%s)''',(profile,uuid4(),run,cqid,correct,correct))
                    payload=client.get(f'/api/runs/{run}/questions/{cqid}/explanation').json()
                    assert payload['status']=='ready'
                    assert not {v['id'] for v in payload.get('videos',[])} & {r['segment_id'] for r in rows}
                    report['shared_point_without_individual_review_gets_no_batch_video']=cqid
                for row in c.execute('''SELECT DISTINCT s.number FROM regulation_video_segment m
                    JOIN video_segment v ON v.id=m.segment_id JOIN regulation_block b ON b.id=m.block_id
                    JOIN regulation_section s ON s.id=b.section_id WHERE v.video_id=ANY(%s)''',(batch_video_ids,)):
                    response=client.get(f'/api/theory/sections/{row["number"]}')
                    assert response.status_code==200
                    fixtures['sections'][str(row['number'])]=response.json()
                # The exam is synthetic and will be rolled back along with this profile/run.
                c.execute('''INSERT INTO exam_attempt(run_id,profile_id,category_code,deadline_at,mapping_version)
                    VALUES(%s,%s,'B',now()+interval '20 minutes','SYNTHETIC-VIDEO-BATCH')''',(run,profile))
                for qid in qids:
                    response=client.get(f'/api/runs/{run}/questions/{qid}/explanation')
                    assert response.status_code==403
                    assert 'rules' not in response.json() and 'videos' not in response.json()
                    report['during_exam_denied'].append(qid)
                for row in rows:
                    response=client.get(f'/api/theory/videos/{row["video_id"]}?start={row["start_seconds"]}&end={row["end_seconds"]}')
                    assert response.status_code==403
                for vid in fixtures['videos']:
                    payload=client.get(f'/api/theory/videos/{vid}').json()
                    assert not payload.get('chapters') and not payload.get('segments')
                for number in fixtures['sections']:
                    payload=client.get(f'/api/theory/sections/{number}').json()
                    assert all(not b.get('video_explanations') for b in payload['section']['blocks'])
                report['direct_clip_and_theory_links_blocked_during_exam']=True
        assert c.execute('SELECT 1 FROM anonymous_profile WHERE id=%s',(profile,)).fetchone() is None
        assert c.execute('SELECT 1 FROM learning_run WHERE id=%s',(run,)).fetchone() is None
    report['synthetic_profile_run_answers_exam_fully_rolled_back']=True
    atomic_json(BATCH/'validation/api-fixtures.json',json.loads(json.dumps(fixtures,default=str)))
    atomic_json(BATCH/'validation/api-checks.json',report)
    print(json.dumps(report,ensure_ascii=False,indent=2))


if __name__=='__main__':
    check()
