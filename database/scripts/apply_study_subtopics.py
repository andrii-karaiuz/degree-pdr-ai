"""Apply a local, content-reviewed partition without rewriting the source bank."""
import argparse,hashlib,json
from pathlib import Path
from psycopg.types.json import Jsonb
from local_postgres import ProjectPostgres

TITLES={
 '33.1':'Попереджувальні знаки','33.2':'Знаки пріоритету',
 '33.3':'Заборонні знаки','33.4':'Наказові знаки',
 '33.5':'Інформаційно-вказівні знаки','33.6':'Знаки сервісу',
 '33.7':'Таблички до дорожніх знаків',
 '33.8':'Дорожні знаки — потребують класифікації',
}

def apply_partition(conn,manifest):
    if manifest.get('format')!='degree-pdr-study-partition/1':raise ValueError('Unknown classification format')
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(hashtextextended('degree-pdr-study-partition',0))")
        parent=conn.execute("SELECT * FROM topic WHERE code='33' AND release_id=(SELECT id FROM bank_release WHERE edition=%s)",(manifest['edition'],)).fetchone()
        if not parent:raise ValueError('Source release/topic not found')
        source=conn.execute('SELECT id,source_key,content_sha256 FROM question WHERE topic_id=%s',(parent['id'],)).fetchall()
        actual={q['source_key']:q for q in source};records=manifest['records']
        if len(records)!=len(actual) or len({r['source_key'] for r in records})!=len(records) or set(actual)!={r['source_key'] for r in records}:
            raise ValueError('Classification must cover every source question exactly once')
        for r in records:
            q=actual[r['source_key']]
            if r['content_sha256']!=q['content_sha256'] or r['topic_code'] not in TITLES:raise ValueError('Wrong content fingerprint or subtopic')
            if r['status']!=('needs_review' if r['topic_code']=='33.8' else 'content_reviewed'):raise ValueError('Invalid review state')
            if not r.get('evidence',{}).get('basis'):raise ValueError('Missing content evidence')
            assets=conn.execute('SELECT m.sha256,m.local_path FROM question_media qm JOIN media_asset m ON m.id=qm.media_id WHERE qm.question_id=%s ORDER BY qm.ordinal',(q['id'],)).fetchall()
            if r['evidence'].get('media_sha256')!=[a['sha256'] for a in assets]:raise ValueError('Media evidence differs')
            for a in assets:
                if hashlib.sha256(Path(a['local_path']).read_bytes()).hexdigest()!=a['sha256']:raise ValueError('Damaged source image')
        children={}
        for code,title in TITLES.items():
            conn.execute('INSERT INTO topic(release_id,code,title) VALUES(%s,%s,%s) ON CONFLICT(release_id,code) DO NOTHING',(parent['release_id'],code,title))
            child=conn.execute('SELECT id,title FROM topic WHERE release_id=%s AND code=%s',(parent['release_id'],code)).fetchone()
            if child['title']!=title:raise ValueError('Existing topic title differs')
            conn.execute('INSERT INTO study_subtopic(topic_id,parent_topic_id,release_id,needs_review) VALUES(%s,%s,%s,%s) ON CONFLICT DO NOTHING',(child['id'],parent['id'],parent['release_id'],code=='33.8'))
            children[code]=child['id']
        for r in records:
            q=actual[r['source_key']];child=children[r['topic_code']]
            old=conn.execute('SELECT topic_id,status,evidence FROM question_study_topic WHERE question_id=%s',(q['id'],)).fetchone()
            if old:
                if old!={'topic_id':child,'status':r['status'],'evidence':r['evidence']}:raise ValueError('Existing classification differs; explicit reviewed correction required')
                continue
            conn.execute('''INSERT INTO question_study_topic(question_id,release_id,source_topic_id,topic_id,status,evidence)
                VALUES(%s,%s,%s,%s,%s,%s)''',(q['id'],parent['release_id'],parent['id'],child,r['status'],Jsonb(r['evidence'])))
        return {'source_questions':len(actual),'assigned':len(records),'needs_review':sum(r['status']=='needs_review' for r in records)}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('manifest',type=Path);p.add_argument('--apply',action='store_true');args=p.parse_args()
    manifest=json.loads(args.manifest.read_text(encoding='utf-8'))
    with ProjectPostgres().connect() as conn:
        conn.execute('SET default_transaction_read_only=off')
        with conn.transaction(force_rollback=not args.apply):
            report=apply_partition(conn,manifest)
    print(json.dumps({'applied':args.apply,**report}))

if __name__=='__main__':main()
