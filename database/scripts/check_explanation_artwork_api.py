"""Exercise every confirmed explanation through the running API, fresh profile only."""
import hashlib,json,sys
from pathlib import Path
from uuid import uuid4
import httpx

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from local_postgres import ProjectPostgres

RUN=ROOT/'database/generated/explanation-illustrations'
CATEGORIES=['A','A1','B','B1','BE','C','C1','CE','C1E','D','D1','DE','D1E','T']


def main():
 expected={q['question_id']:q for name in ('explanation-pilot-300.json','explanation-expanded-review.json')
  for q in json.loads((ROOT/'docs/illustrations'/name).read_text(encoding='utf8'))['questions']}
 with ProjectPostgres().connect() as db,httpx.Client(base_url='http://127.0.0.1:8000',timeout=60) as client:
  external=[r['question_id'] for r in db.execute("SELECT question_id FROM question_explanation WHERE review_status='verified'")]
  candidates=[r['question_id'] for r in db.execute("SELECT question_id FROM question_rule_review WHERE status='candidate'")]
  other_unverified=[r['id'] for r in db.execute('SELECT id FROM practice_question ORDER BY id')
   if r['id'] not in expected and r['id'] not in external and r['id'] not in candidates]
  ids=list(expected)+external+candidates+other_unverified
  assert len(ids)==len(set(ids))
  headers={'X-CSRF-Token':client.get('/api/session').json()['csrf_token']}
  profile=db.execute('SELECT id FROM anonymous_profile WHERE token_sha256=%s',
   (hashlib.sha256(client.cookies['pdr_anonymous'].encode()).hexdigest(),)).fetchone()['id']
  def api(method,path,body=None,status=200,extra=None):
   r=client.request(method,path,headers={**headers,**(extra or {})},json=body)
   assert r.status_code==status,(path,r.status_code,r.text[:200]);return r
  run=api('POST','/api/runs',{'request_id':str(uuid4()),'size':len(ids),'categories':CATEGORIES,'question_ids':ids}).json()
  correct={r['question_id']:r['ordinal'] for r in db.execute('SELECT question_id,ordinal FROM practice_answer_option WHERE is_correct AND question_id=ANY(%s)',(ids,))}
  selected_count=placements=ready=0;cases=[];first_image=None
  for index,q in enumerate(run['questions'],1):
   qid=q['id'];base=f"/api/runs/{run['id']}/questions/{qid}/explanation"
   # Guessing a real selection ID still must not yield hints before answering.
   api('GET',base,status=403)
   api('GET',base+'/illustrations/1',status=403)
   api('POST','/api/answers',{'run_id':run['id'],'question_id':qid,'selected_ordinal':correct[qid],'attempt_id':str(uuid4())})
   result=api('GET',base).json()
   if qid in candidates or qid in other_unverified:
    assert result['status']!='ready' and not result.get('rules') and not result.get('illustrations');continue
   assert result['status']=='ready',(qid,result)
   ready+=1
   selections=expected.get(qid,{}).get('selections',[])
   images=result.get('illustrations',[])
   assert len(images)==len(selections),(qid,len(images),len(selections))
   by_block={r['block_id']:r for r in result['rules']}
   seen={i['sha256'] for i in db.execute('SELECT a.sha256 FROM question_media m JOIN media_asset a ON a.id=m.media_id WHERE m.question_id=%s',(qid,))}
   for selection in selections:
    stored=db.execute('SELECT id FROM explanation_illustration WHERE question_id=%s AND illustration_id=%s',(qid,selection['illustration_id'])).fetchone()['id']
    image=next(i for i in images if i['id']==stored)
    assert image['block_id']==selection['block_id'] and image['block_id'] in by_block
    assert image['title']==selection['caption'] and selection['illustration_sha256'] not in seen
    seen.add(selection['illustration_sha256'])
    response=api('GET',image['url']);assert hashlib.sha256(response.content).hexdigest()==selection['illustration_sha256']
    cache=response.headers['cache-control']
    assert 'no-store' in cache or ('private' in cache and 'must-revalidate' in cache),cache
    cached=api('GET',image['url'],status=304,extra={'If-None-Match':response.headers['etag']});assert not cached.content
    placements+=1
    if not first_image:first_image=(image['url'],response.headers['etag'],base)
   selected_count+=bool(images)
   cases.append({'question_id':qid,'source_key':q['source_key'],'images':len(images),'status':result['status'],'exact_blocks_and_hashes':True})
   if index%200==0:print(f'API {index}/{len(ids)} checked',flush=True)
  assert first_image
  exam=api('POST','/api/exams',{'request_id':str(uuid4()),'category':'B'}).json()
  try:
   api('GET',first_image[2],status=403)
   api('GET',first_image[0],status=403,extra={'If-None-Match':first_image[1]})
   assert 'correct_ordinal' not in json.dumps(exam) and 'correct_answer' not in json.dumps(exam)
  finally:api('POST',f"/api/exams/{exam['id']}/finish")
  api('GET',first_image[0],status=304,extra={'If-None-Match':first_image[1]})
  api('POST',f"/api/runs/{run['id']}/finish")
  report={'passed':True,'fresh_profile_only':True,'profile_id':str(profile),'confirmed_checked':ready,
   'candidate_questions_hidden':len(candidates),'other_unverified_explanations_hidden':len(other_unverified),
   'explanations_with_images':selected_count,'placements_checked':placements,
   'confirmed_without_additional_images':ready-selected_count,'all_media_hashes_and_304_checked':True,
   'before_answer_and_active_exam_denied':True,'questions':cases}
  (RUN/'api-all-confirmed.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
  print(json.dumps({k:v for k,v in report.items() if k!='questions'}),flush=True)


if __name__=='__main__':main()
