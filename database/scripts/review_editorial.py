"""Checkpointed offline editorial work. Never writes to PostgreSQL or publishes."""
import argparse,copy,hashlib,json,re,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
OUT=ROOT/'database/generated/review-editorial/20261116'
UI=ROOT/'database/review-ui'
SAMPLES={'2:23','10:18','12:4','15:3','15:49','33:149'}

def read(p):return json.loads(p.read_text(encoding='utf8'))
def write(p,d):
    p.parent.mkdir(parents=True,exist_ok=True);tmp=p.with_suffix(p.suffix+'.tmp')
    tmp.write_text(json.dumps(d,ensure_ascii=False,indent=2)+'\n',encoding='utf8');tmp.replace(p)

def build():
    original=(OUT/'before/index.html').read_text(encoding='utf8')
    data=json.loads(re.search(r'<script id="review-data" type="application/json">(.*?)</script>',original,re.S)[1])
    current_html=(UI/'index.html').read_text(encoding='utf8')
    prior_data=json.loads(re.search(r'<script id="review-data" type="application/json">(.*?)</script>',current_html,re.S)[1])
    prior_questions={q['id']:q for q in prior_data['questions']}
    legacy=read(ROOT/'database/generated/expert-review/20261114/interactive-review/questions.json')
    legacy_questions={q['id']:q for q in legacy['questions']}
    assert {(q['id'],q['source_key'],q['body']) for q in legacy['questions']}=={(q['id'],q['source_key'],q['body']) for q in data['questions']}
    live=read(OUT/'live-questions.json');editorial=read(OUT/'authored.json')
    audit=read(ROOT/'backend/app/data/answer-key-review.json')['cases']
    registry={r['question']['source_key']:r for r in read(ROOT/'database/generated/expert-review/20261114/teacher/registry.json')['records']}
    previous={str(q['id']):{'question_sha256':q['question_sha256'],'state_sha256':q['state_sha256'],
        'initial_text':q['proposal']['text'] or q['current']['text'] or ''} for q in data['questions']}
    data['compatibility']={'dataset_id':data['dataset_id'],'previous_dataset_ids':[legacy['dataset_id']], 'previous_snapshots':previous}
    for q in data['questions']:
        p=prior_questions[q['id']]
        old=prior_data.get('compatibility',{}).get('previous_snapshots',{}).get(str(q['id']),{})
        previous[str(q['id'])]['initial_texts']=list(dict.fromkeys([
            previous[str(q['id'])]['initial_text'],p['proposal']['text'] or '',
            legacy_questions[q['id']]['proposal']['text'] or legacy_questions[q['id']]['current']['text'] or '',
            *old.get('initial_texts',[])]))
        snapshots=old.get('snapshots',[])+[
            {'question_sha256':p['question_sha256'],'state_sha256':p['state_sha256']},
            {k:legacy_questions[q['id']][k] for k in ('question_sha256','state_sha256')},
            {k:previous[str(q['id'])][k] for k in ('question_sha256','state_sha256')}]
        previous[str(q['id'])]['snapshots']=list({json.dumps(s,sort_keys=True):s for s in snapshots}.values())
    counts={'ready':0,'conflict':0,'insufficient_sources':0,'awaiting_content_review':0}
    for q in data['questions']:
        actual=live[str(q['id'])];q['options']=actual['options'];q['question_sha256']=actual['sha256']
        if q['source_key'] in ('56:17','53:37'):
            row=registry[q['source_key']];q['risk']=row['risk'];q['reason']=row['reason'];q['state_sha256']=row['state_sha256']
            if q['source_key']=='56:17':q['current']={'text':row['proposed_explanation'],'published':True}
        q['previous_proposal']=copy.deepcopy(q['proposal'])
        if q['source_key'] in SAMPLES:
            q['proposal']['complete']=True;q['editorial_status']='ready';q['approval_blocked']=False
        elif q['source_key'] in editorial:
            edit=editorial[q['source_key']];q['proposal']={'text':edit['text'],'note':'','complete':edit['status']=='ready'}
            q['editorial_status']=edit['status'];q['approval_blocked']=edit['status']!='ready';q['editorial_notes']=edit.get('notes','')
            if edit.get('source'):q['sources'].append(edit['source'])
        else:
            q['proposal']={'text':'','note':'','complete':False}
            q['editorial_status']='insufficient_sources' if q['queue']=='external_no_source' else 'awaiting_content_review'
            q['approval_blocked']=True
            q['editorial_notes']='Потрібне індивідуальне опрацювання джерела й навчального пояснення. Попередню довідку перенесено до деталей; це не готовий текст.'
        case=audit.get(q['source_key'],{})
        if case.get('status') in ('confirmed_key_error','open_official_pdf_discrepancy'):
            q['approval_blocked']=True;q['editorial_status']='conflict'
            q['editorial_notes']=case.get('reason','')+' '+q.get('editorial_notes','')
        counts[q['editorial_status']]+=1
    # Preserve the existing storage namespace. Exact prior hashes are accepted
    # only by a documented migration; manual edits/decisions stay intact.
    data['editorial_revision']='20261116-3'
    html=(UI/'index.html').read_text(encoding='utf8')
    match=re.search(r'(<script id="review-data" type="application/json">)(.*?)(</script>)',html,re.S)
    encoded=json.dumps(data,ensure_ascii=False,separators=(',',':')).replace('<','\\u003c')
    html=html[:match.start(2)]+encoded+html[match.end(2):]
    scripts=list(re.finditer(r'<script>(.*?)</script>',html,re.S))
    assert len(scripts)==2
    for script,name in reversed(list(zip(scripts,('model.js','app.js')))):
        html=html[:script.start(1)]+(UI/name).read_text(encoding='utf8')+html[script.end(1):]
    (UI/'index.html').write_text(html,encoding='utf8')
    write(OUT/'dataset.json',data)
    write(UI/'data.json',data)
    # Each packet is independently resumable; pending work is explicitly pending.
    packets=[]
    for start in range(0,468,30):
        batch=data['questions'][start:start+30]
        state={'start':start,'end':start+len(batch),'status':'complete' if all(q['source_key'] in editorial or q['source_key'] in SAMPLES for q in batch) else 'incomplete',
            'records':[{'source_key':q['source_key'],'status':q['editorial_status'],'question_sha256':q['question_sha256']} for q in batch]}
        write(OUT/f'packets/{start//30+1:02}.json',state);packets.append(state)
    covered=sum(q['source_key'] in editorial or q['source_key'] in SAMPLES for q in data['questions'])
    problems=[{'source_key':q['source_key'],'question_id':q['id'],'status':q['editorial_status'],
        'has_learning_text':bool(q['proposal']['text']),'reason':q.get('editorial_notes',''),
        'sources':[s['source_url'] for s in q['sources'] if s.get('source_url')]} for q in data['questions'] if q['approval_blocked']]
    write(UI/'problems.json',problems)
    write(OUT/'progress.json',{'total':468,'counts':counts,'complete':covered==468,'all_explanations_ready':counts['ready']==468,
        'individually_processed':covered,'with_text':sum(bool(q['proposal']['text']) for q in data['questions']),'packets':len(packets),
        'completed_packets':sum(b['status']=='complete' for b in packets),'authored':list(editorial),
        'next_pending':[q['source_key'] for q in data['questions'] if q['editorial_status']=='awaiting_content_review'][:30],
        'postgres_writes':0,'automatic_publications':0})
    print(json.dumps(counts,ensure_ascii=False))

if __name__=='__main__':build()
