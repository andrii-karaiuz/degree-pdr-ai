"""One authorized, backed-up correction. Never updates historical learner rows."""
import copy,csv,json,shutil
import sys
from datetime import datetime,timezone
from pathlib import Path
from psycopg.types.json import Jsonb
from local_postgres import ProjectPostgres,ROOT
sys.path.insert(0,str(ROOT))
from prepare_video_pilot import digest
from transcribe_video_pilot import atomic_json
from bank_adapter import fingerprint
from backend.app.explanations import question_snapshot

OUT=ROOT/'database/generated/answer-key-audit/20261116'
FINAL=ROOT/'database/generated/quality-release/final-release'
NOTE='16.11.2026: за прямим дозволом користувача ключ 33:293 виправлено 3 → 5. Оригінальна таблиця відповідей, стор. 7, комірка №293 містить 5; ілюстрація стор. 336 і ПДР 3.34 підтверджують знак №5. Помилка виникла в explicit_visual_review 58621f11-a879-4847-bfbb-b278ea264bd6, не у PDF чи імпорті. Попередні відповіді та оцінки не перераховано. Це виправлення ключа, не незалежне експертне погодження пояснення.'

def write(p,d):atomic_json(p,d)

def apply():
    backup=json.loads((OUT/'backup.json').read_text());assert digest(ROOT/backup['path'])==backup['sha256']
    prior=json.loads((OUT/'database-before.json').read_text(encoding='utf8'))
    row=next(r for r in prior['bank_record_review'] if r['source_key']=='33:293');payload=copy.deepcopy(row['payload'])
    assert payload['correct_ordinal']==3
    payload['correct_ordinal']=5
    for o in payload['options']:o['is_correct']=o['ordinal']==5
    proof={'method':'authorized_source_key_correction','old_ordinal':3,'correct_ordinal':5,
        'authorizing_user_request':True,'independent_expert_confirmation':False,
        'key_pdf_sha256':'40d2db5467af027c3e806db51bba9517be2e8487a8ad2d22a2bebf8c3830ccc6',
        'question_pdf_sha256':'1aa8cb2f95262d1d72a9ee63e82daa68f7a23f75fb627f2c986cb5bc20fe0cbf',
        'illustration_sha256':'5622558474d91599e53b925479a119cf7001e96ca6f8ba5718603e34ef0c2047',
        'original_visual_event':payload['answer_evidence'],'note':NOTE}
    # Preserve the original source-bound evidence; append its documented correction.
    payload['answer_evidence']=copy.deepcopy(payload['answer_evidence'])
    payload['answer_evidence']['authorized_correction']=proof
    payload['quality']['corrections'].append(proof)
    write(OUT/'correction-proof.json',proof)
    with ProjectPostgres().connect() as c,c.transaction():
        c.execute("SET LOCAL lock_timeout='5s'")
        q=c.execute("SELECT id FROM question WHERE source_key='33:293' FOR UPDATE").fetchone();assert q['id']==1359
        old=c.execute('SELECT ordinal,is_correct FROM answer_option WHERE question_id=1359 ORDER BY ordinal').fetchall()
        if [x['ordinal'] for x in old if x['is_correct']]==[5]:return
        assert [x['ordinal'] for x in old if x['is_correct']]==[3]
        # The existing immutable guard has no maintenance mode. Disable only this
        # one guard under the table lock, for these two rows, within one transaction.
        # Any failure rolls back both the correction and the trigger DDL.
        c.execute('ALTER TABLE answer_option DISABLE TRIGGER immutable_option')
        history_before=c.execute("SELECT count(*) AS count,md5(coalesce(string_agg(h,'' ORDER BY h),'')) AS digest FROM (SELECT md5(row_to_json(t)::text) h FROM learning_attempt t WHERE question_id=1359) a").fetchone()
        assert c.execute('UPDATE answer_option SET is_correct=(ordinal=5) WHERE question_id=1359 AND ordinal IN (3,5)').rowcount==2
        c.execute('SET CONSTRAINTS ALL IMMEDIATE')
        c.execute('ALTER TABLE answer_option ENABLE TRIGGER immutable_option')
        c.execute("UPDATE bank_record_review SET payload=%s,updated_at=clock_timestamp() WHERE question_id=1359",(Jsonb(payload),))
        history_after=c.execute("SELECT count(*) AS count,md5(coalesce(string_agg(h,'' ORDER BY h),'')) AS digest FROM (SELECT md5(row_to_json(t)::text) h FROM learning_attempt t WHERE question_id=1359) a").fetchone()
        assert history_before==history_after
        current=question_snapshot(c,1359)
        assert [o['ordinal'] for o in current['options'] if o['is_correct']]==[5]
        assert c.execute("SELECT tgenabled FROM pg_trigger WHERE tgname='immutable_option' AND tgrelid='answer_option'::regclass").fetchone()['tgenabled']=='O'
    write(OUT/'database-correction.json',{'question_id':1359,'old_ordinal':3,'new_ordinal':5,
        'history_before':history_before,'history_after':history_after,'historical_results_recalculated':False,
        'immutable_trigger_reenabled':True,'proof':proof,'question_after':current})
    # Update only current canonical artifacts, keeping raw PDF/extraction/events intact.
    for name in ('bank.json','confirmed.json'):
        p=FINAL/name;d=json.loads(p.read_text(encoding='utf8'))
        for i,r in enumerate(d['records']):
            if r['source_key']=='33:293':d['records'][i]=payload
        write(p,d)
    p=FINAL/'import-bundle.json';d=json.loads(p.read_text(encoding='utf8'))
    for r in d['records']:
        if r['source_key']=='33:293':r['payload']=payload
    d['input_bank_sha256']=digest(FINAL/'bank.json');d['bundle_sha256']=fingerprint({k:v for k,v in d.items() if k not in ('bundle_sha256','input_bank','input_bank_sha256')});write(p,d)
    p=FINAL/'postgres-projection.json';d=json.loads(p.read_text(encoding='utf8'));qid=next(q['id'] for q in d['tables']['question'] if q['source_key']=='33:293')
    for o in d['tables']['answer_option']:
        if o['question_id']==qid:o['is_correct']=o['ordinal']==5
    write(p,d)
    p=FINAL/'review-workstation/sections/33.json';d=json.loads(p.read_text(encoding='utf8'))
    for r in d['records']:
        if r['source_key']=='33:293':
            r['record']=payload
            if 'payload' in r:r['payload']=payload
    write(p,d)
    for name in ('checksums.json','artifact-checksums.json'):
        p=FINAL/name;d=json.loads(p.read_text(encoding='utf8'))
        for key in d:
            f=FINAL/key
            if f.is_file():d[key]=digest(f)
        write(p,d)
    teacher=ROOT/'database/generated/expert-review/20261114/teacher'
    p=teacher/'registry.json';d=json.loads(p.read_text(encoding='utf8'));r=next(r for r in d['records'] if r['question']['id']==1359)
    r['question']=json.loads(json.dumps(current,default=str));r['reason']=NOTE
    r['risk']['classification']='resolved_authorized_key_correction';r['risk']['detail']=NOTE
    r['key_correction']=proof
    write(p,d);(teacher/'registry.sha256').write_text(digest(p)+'\n',encoding='utf8')
    p=teacher/'decisions.csv'
    with p.open(encoding='utf-8-sig',newline='') as f:reader=csv.DictReader(f,delimiter=';');fields=reader.fieldnames;rows=list(reader)
    from expert_review import readonly_cells
    for cell in rows:
        if cell['question_id']=='1359':cell.update(readonly_cells(r))
    with p.open('w',encoding='utf-8-sig',newline='') as f:w=csv.DictWriter(f,fields,delimiter=';');w.writeheader();w.writerows(rows)
    p=teacher/'register.md';s=p.read_text(encoding='utf8');start=s.index('<a id="q-1359"></a>');end=s.find('<a id=',start+1);end=len(s) if end<0 else end
    part=s[start:end].replace('**Збережений ключ:** 3.','**Збережений ключ:** 5.');part+='\n**Виправлення ключа:** '+NOTE+'\n\n';p.write_text(s[:start]+part+s[end:],encoding='utf8')
    p=teacher/'risk-cases.md';s=p.read_text(encoding='utf8');s+='\n\nОновлення 16.11.2026: '+NOTE+'\n';p.write_text(s,encoding='utf8')
    print('Corrected only 33:293; history preserved; current artifacts refreshed.')

if __name__=='__main__':apply()
