"""Local-only, resumable candidate retrieval and explicit reviewed publication.

Retrieval scores only propose candidates. They never confirm a normative link.
Official question/option bodies and review bundles must stay under generated/.
"""
import argparse,json,math,re,sys
from collections import Counter
from pathlib import Path
from psycopg.types.json import Jsonb
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from backend.app.explanations import question_snapshot,text_sha
from local_postgres import ProjectPostgres


def tokens(text):return Counter(re.findall(r'[\wʼ’\']{3,}',text.casefold()))
def propose(c,ids):
    revision=c.execute('SELECT * FROM regulation_revision WHERE is_current').fetchone()
    blocks=c.execute("SELECT b.*,s.number AS section_number FROM regulation_block b JOIN regulation_section s ON s.id=b.section_id WHERE b.revision_id=%s AND b.kind IN ('clause','paragraph')",(revision['id'],)).fetchall()
    terms=[tokens(b['body']) for b in blocks];df=Counter(t for doc in terms for t in doc)
    idf={t:math.log((1+len(blocks))/(1+n))+1 for t,n in df.items()}
    vectors=[{t:(1+math.log(n))*idf[t] for t,n in doc.items()} for doc in terms]
    norms=[math.sqrt(sum(n*n for n in doc.values())) or 1 for doc in vectors]
    rows=[]
    for identity in ids:
        q=question_snapshot(c,identity)
        text=q['body']+' '+ ' '.join(o['body'] for o in q['options'])+' '+next(o['body'] for o in q['options'] if o['is_correct'])
        v={t:(1+math.log(n))*idf[t] for t,n in tokens(text).items() if t in idf};norm=math.sqrt(sum(n*n for n in v.values())) or 1
        scored=sorted(((sum(n*doc.get(t,0) for t,n in v.items())/norm/length,i) for i,(doc,length) in enumerate(zip(vectors,norms))),reverse=True)[:5]
        rows.append({**q,'status':'candidate','rationale':'Лексичний пошук є лише підказкою; потрібне зіставлення змісту, всіх варіантів та ілюстрацій із нормою.',
            'images_reviewed':not q['images'],'links':[{'locator':blocks[i]['locator'],'number':blocks[i]['number'],'section':blocks[i]['section_number'],
                'block_sha256':text_sha(blocks[i]['body']),'body':blocks[i]['body'],'score':round(score,5),'status':'candidate','application_text':''} for score,i in scored]})
    return {'format':'pdr-question-rules/1','revision_id':revision['id'],'revision_sha256':revision['source_sha256'],'source_url':revision['source_url'],'records':rows}


def publish(c,bundle,allow_verified=False):
    revision=c.execute('SELECT * FROM regulation_revision WHERE id=%s AND is_current',(bundle['revision_id'],)).fetchone()
    if not revision or revision['source_sha256']!=bundle['revision_sha256']:raise ValueError('Normative edition changed')
    seen=set();counts=Counter()
    for row in bundle['records']:
        q=question_snapshot(c,row['id'])
        if q['id'] in seen:raise ValueError('Duplicate question in batch')
        seen.add(q['id'])
        if q['sha256']!=row['sha256'] or q['source_key']!=row['source_key']:raise ValueError('Question/options/key/images changed')
        status=row['status'];links=row.get('links',[])
        if status not in ('verified','candidate','no_direct_rule'):raise ValueError('Unknown review status')
        if len(row['rationale'].strip())<25:raise ValueError('Missing content rationale')
        if status!='candidate' and (not allow_verified or not row.get('reviewer') or row['reviewer']=='unreviewed'):raise ValueError('A reviewed decision needs an explicit reviewer and publication flag')
        if status=='verified' and (not allow_verified or not links or q['images'] and not row.get('images_reviewed')):raise ValueError('Explicit content/image review is required')
        if status=='no_direct_rule' and links:raise ValueError('No-direct-rule review must not assign a rule')
        if status=='verified' and any(x.get('status')!='verified' for x in links):raise ValueError('Partially reviewed explanation')
        reviewed_candidate=(status=='candidate' and row.get('content_reviewed') is True)
        if reviewed_candidate and (not allow_verified or not row.get('reviewer') or row['reviewer']=='unreviewed'):
            raise ValueError('A candidate content review needs an explicit reviewer and publication flag')
        evidence={'method':'content_review' if status!='candidate' or reviewed_candidate else 'retrieval_only','reviewer':row.get('reviewer','unreviewed'),
            'images_reviewed':row.get('images_reviewed',False),'rationale':row['rationale'],
            'links':[{'locator':x['locator'],'sha256':x['block_sha256'],'priority':i,'application_sha256':text_sha(x.get('application_text',''))} for i,x in enumerate(links,1)]}
        if row.get('secondary_review'):
            if not allow_verified or row.get('content_reviewed') is not True:raise ValueError('Secondary review requires explicit content review')
            secondary=row['secondary_review']
            if secondary.get('edition_date')!=str(revision['edition_date']) or secondary.get('question_and_all_options_read') is not True:
                raise ValueError('Secondary review must cover every option in the selected edition')
            if row.get('reviewer','').startswith('codex') and secondary.get('independent_expert_review') is not False:
                raise ValueError('Codex content review is not independent expert certification')
            evidence['secondary_review']=row['secondary_review']
        old=c.execute('SELECT * FROM question_rule_review WHERE question_id=%s AND revision_id=%s FOR UPDATE',(q['id'],revision['id'])).fetchone()
        if old and old['status']!='candidate':
            if (old['status'],old['question_sha256'],old['rationale'])!=(status,q['sha256'],row['rationale']):raise ValueError('Preserve an existing reviewed decision')
            actual=c.execute('''SELECT b.locator,m.block_sha256,m.application_text,m.review_status FROM regulation_question m JOIN regulation_block b ON b.id=m.block_id
                WHERE m.question_id=%s AND m.revision_id=%s ORDER BY m.priority,b.position''',(q['id'],revision['id'])).fetchall()
            expected=[{'locator':x['locator'],'block_sha256':x['block_sha256'],'application_text':x.get('application_text',''),'review_status':x['status']} for x in links]
            if actual!=expected:raise ValueError('Existing published rules differ; use a separate reviewed correction')
            if 'links' not in old['evidence']:
                # Add the manifest only when the explicitly reviewed input and
                # every already-published target match the old proof exactly.
                if {k:v for k,v in evidence.items() if k!='links'}!=old['evidence']:raise ValueError('Existing review proof differs')
                c.execute('UPDATE question_rule_review SET evidence=%s WHERE question_id=%s AND revision_id=%s',(Jsonb(evidence),q['id'],revision['id']))
            elif old['evidence']!=evidence:raise ValueError('Existing reviewed link manifest differs')
            counts['unchanged']+=1;continue
        # Validate every target before replacing only this question's candidates.
        targets=[]
        for priority,link in enumerate(links,1):
            block=c.execute('SELECT * FROM regulation_block WHERE revision_id=%s AND locator=%s',(revision['id'],link['locator'])).fetchone()
            if not block or text_sha(block['body'])!=link['block_sha256']:raise ValueError('Normative block changed or is absent')
            if link['status'] not in ('candidate','verified') or link['status']=='verified' and not allow_verified:raise ValueError('Explicit publication required')
            targets.append((priority,link,block))
        c.execute("DELETE FROM regulation_question WHERE question_id=%s AND revision_id=%s AND review_status='candidate'",(q['id'],revision['id']))
        for priority,link,block in targets:
            c.execute('''INSERT INTO regulation_question(question_id,block_id,revision_id,priority,review_status,evidence,application_text,question_sha256,block_sha256,source_url,reviewed_at)
                VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,CASE WHEN %s='verified' THEN clock_timestamp() END)''',
                (q['id'],block['id'],revision['id'],priority,link['status'],Jsonb(evidence),link.get('application_text',''),q['sha256'],link['block_sha256'],revision['source_url'].split('#')[0]+'#'+block['source_anchor'],link['status']))
        c.execute('''INSERT INTO question_rule_review(question_id,revision_id,status,source_url,rationale,question_sha256,evidence) VALUES(%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT(question_id,revision_id) DO UPDATE SET status=excluded.status,rationale=excluded.rationale,question_sha256=excluded.question_sha256,evidence=excluded.evidence,reviewed_at=clock_timestamp()''',
            (q['id'],revision['id'],status,revision['source_url'],row['rationale'],q['sha256'],Jsonb(evidence)))
        counts[status]+=1
    return dict(counts)


def local_file(value):
    p=Path(value).resolve()
    if not p.is_relative_to(ROOT/'database/generated'):raise ValueError('Review material must stay outside Git under database/generated/')
    return p


def main():
    p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest='command',required=True)
    get=sub.add_parser('prepare');get.add_argument('--output',required=True);get.add_argument('--limit',type=int,default=100);get.add_argument('--offset',type=int,default=0);get.add_argument('--after-id',type=int,default=0)
    put=sub.add_parser('publish');put.add_argument('--input',required=True);put.add_argument('--apply',action='store_true');put.add_argument('--publish-reviewed',action='store_true')
    a=p.parse_args()
    with ProjectPostgres().connect() as c:
        if a.command=='prepare':
            if not 1<=a.limit<=200 or a.offset<0 or a.after_id<0:raise ValueError('Use batches of 1–200 and a nonnegative cursor')
            ids=[r['id'] for r in c.execute("SELECT q.id FROM practice_question q WHERE q.id>%s AND NOT EXISTS(SELECT 1 FROM question_rule_review v JOIN regulation_revision r ON r.id=v.revision_id WHERE v.question_id=q.id AND r.is_current) ORDER BY q.id LIMIT %s OFFSET %s",(a.after_id,a.limit,a.offset))]
            target=local_file(a.output);target.parent.mkdir(parents=True,exist_ok=True)
            bundle=propose(c,ids);bundle['cursor_after_id']=ids[-1] if ids else a.after_id
            with target.open('x',encoding='utf8') as f:json.dump(bundle,f,ensure_ascii=False,indent=2,default=str)
            print(json.dumps({'prepared':len(ids),'output':str(target),'publication':False}))
        else:
            c.execute('SET default_transaction_read_only=off')
            with c.transaction(force_rollback=not a.apply):result=publish(c,json.loads(local_file(a.input).read_text(encoding='utf8')),a.publish_reviewed)
            print(json.dumps({'applied':a.apply,'counts':result}))

if __name__=='__main__':main()
