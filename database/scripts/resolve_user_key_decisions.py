"""Backed-up, explicitly authorized 56:17 correction; 53:37 remains 3 with open PDF discrepancy.

No learner row is updated. Raw PDFs and immutable original review events remain
unchanged. Current canonical/export/editorial artifacts are refreshed separately.
"""
import argparse,copy,csv,hashlib,json,re,shutil,subprocess,sys,zipfile
from datetime import datetime,timezone
from pathlib import Path
from psycopg import sql
from psycopg.types.json import Jsonb
from local_postgres import ProjectPostgres,ROOT,clean_environment
sys.path.insert(0,str(ROOT))
from backend.app.explanations import question_snapshot,text_sha
from bank_adapter import fingerprint

OUT=ROOT/'database/generated/user-key-decisions/20261116'
FINAL=ROOT/'database/generated/quality-release/final-release'
KEY_SHA='40d2db5467af027c3e806db51bba9517be2e8487a8ad2d22a2bebf8c3830ccc6'
QUESTION_SHA='1aa8cb2f95262d1d72a9ee63e82daa68f7a23f75fb627f2c986cb5bc20fe0cbf'
QIDS=(2181,2270)
NOTE56='16.11.2026: користувач особисто перевірив 56:17 і затвердив варіант №1. Ключ 4 → 1 звірено з оригінальним PDF ГСЦ, с. 11, та локальними ПДР 19.1. Історичні відповіді й оцінки не перераховуються. Це задокументоване рішення користувача, без заяви про незалежну експертну кваліфікацію.'
NOTE53='16.11.2026: користувач особисто перевірив 53:37 і залишив №3 «Камерні і безкамерні». У PDF ГСЦ номер №37 розташований на с. 10, відповідь у продовженні таблиці на с. 11 — №2. Розбіжність залишається відкритою для уточнення. №3 не є офіційно підтвердженим цією таблицею ключем; відповіді в БД не змінено.'
APPLICATION='Правильна відповідь — №1. У темну пору доби незалежно від освітлення дороги пункт 19.1 вимагає фари ближнього або дальнього світла на тягачі та габаритні ліхтарі на причепі. Протитуманні фари не є обов’язковими лише через темну пору доби; примітка дозволяє їх замість ближнього/дальнього світла в умовах недостатньої видимості.'
PERSONAL=('anonymous_profile','answer_event','cleared_run_request','exam_attempt','learner','learner_topic_state',
 'learning_attempt','learning_bookmark','learning_run','learning_run_question','progress_clear_challenge','recommendation',
 'regulation_bookmark','regulation_preference','regulation_progress','session_question','test_session','user_preference')
RELATED=('question','answer_option','bank_record_review','question_rule_review','regulation_question','question_explanation')


def read(path):return json.loads(path.read_text(encoding='utf8'))
def sha(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def write(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    temporary=path.with_suffix(path.suffix+'.tmp')
    temporary.write_text(json.dumps(data,ensure_ascii=False,indent=2,default=str)+'\n',encoding='utf8');temporary.replace(path)
def rel(path):return path.relative_to(ROOT).as_posix()
def table_digest(c,table,where='',args=()):
    return c.execute(sql.SQL("SELECT count(*) n,md5(coalesce(string_agg(to_jsonb(t)::text,'|' ORDER BY to_jsonb(t)::text),'')) digest FROM {} t ").format(sql.Identifier(table))+sql.SQL(where),args).fetchone()
def snapshots(c):
    return {name:question_snapshot(c,qid) for name,qid in [('53:37',2181),('56:17',2270)]}
def derived_paths():
    paths=[]
    for name in ('bank.json','confirmed.json','import-bundle.json','postgres-projection.json','checksums.json','artifact-checksums.json',
                 'review-workstation/sections/53.json','review-workstation/sections/56.json'):
        paths.append(FINAL/name)
    base=ROOT/'database/generated/expert-review/20261114'
    paths.extend(base/'teacher'/n for n in ('registry.json','registry.sha256','decisions.csv','register.md','risk-cases.md','teacher.rar'))
    paths.extend(base/n for n in ('interactive-review/questions.json','interactive-review/index.html','interactive-review.zip'))
    paths.append(ROOT/'backend/app/data/answer-key-review.json')
    paths.extend(ROOT/'database/generated/official-key-comparison/20261116'/name for name in
        ('official-comparison.json','REPORT.html','all-2332.csv'))
    return [p for p in paths if p.exists()]


def backup():
    OUT.mkdir(parents=True,exist_ok=True)
    if (OUT/'backup.json').exists():
        info=read(OUT/'backup.json');assert sha(ROOT/info['database']['path'])==info['database']['sha256'];return info
    db=ProjectPostgres();args=db.connection_args();env=clean_environment();env['PGPASSWORD']=args['password']
    binary=Path(db.settings()['bin']);dump=OUT/'before-correction.dump'
    subprocess.run([str(binary/'pg_dump.exe'),'--host='+args['host'],'--port='+str(args['port']),
        '--username='+args['user'],'--dbname='+args['dbname'],'--no-password','--format=custom','--file='+str(dump)],
        env=env,check=True,capture_output=True)
    listing=subprocess.run([str(binary/'pg_restore.exe'),'--list',str(dump)],check=True,capture_output=True).stdout
    (OUT/'backup-toc.txt').write_bytes(listing)
    # Decode the entire archive without connecting to or restoring any DB.
    subprocess.run([str(binary/'pg_restore.exe'),'--file=NUL',str(dump)],check=True,capture_output=True)
    files=[]
    for path in derived_paths():
        dest=OUT/'derived-before'/path.relative_to(ROOT);dest.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(path,dest)
        files.append({'path':rel(path),'backup_path':rel(dest),'sha256':sha(dest)})
    with db.connect() as c,c.transaction():
        c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        state={'questions':snapshots(c),'related':{},'personal':{t:table_digest(c,t) for t in PERSONAL},
            'other_answers':table_digest(c,'answer_option','WHERE question_id<>2270'),
            'target_history':{str(q):table_digest(c,'learning_attempt','WHERE question_id=%s',(q,)) for q in QIDS}}
        for table in RELATED:
            field='id' if table=='question' else 'question_id'
            state['related'][table]=c.execute(sql.SQL('SELECT * FROM {} WHERE {}=ANY(%s)').format(sql.Identifier(table),sql.Identifier(field)),(list(QIDS),)).fetchall()
    write(OUT/'before-state.json',state)
    info={'created_at':datetime.now(timezone.utc).isoformat(),'database':{'path':rel(dump),'sha256':sha(dump),
        'bytes':dump.stat().st_size,'pg_restore_list_and_full_decode_passed':True},'derived_files':files,
        'state_sha256':sha(OUT/'before-state.json'),'restore_performed':False,'raw_sources_preserved':True}
    write(OUT/'backup.json',info);print('Backup verified:',rel(dump),dump.stat().st_size,flush=True);return info


def correction_proof():
    return {'method':'authorized_source_key_correction','old_ordinal':4,'correct_ordinal':1,
        'authorizing_user_request':True,'user_personally_verified':True,'independent_expert_confirmation':False,
        'key_pdf_sha256':KEY_SHA,'question_pdf_sha256':QUESTION_SHA,'official_pdf_page':11,
        'original_review_event_id':'9501d248-df07-4934-9ee7-9beee6b0ebf5','original_review_event_key':4,
        'actual_official_ordinal':1,'source_reading_error':True,'note':NOTE56}


def update_payloads(payloads):
    payloads=copy.deepcopy(payloads)
    q=payloads['56:17'];assert q['correct_ordinal'] in (4,1)
    q['correct_ordinal']=1
    for option in q['options']:option['is_correct']=option['ordinal']==1
    q['answer_evidence']['authorized_correction']=correction_proof()
    corrections=q['quality'].setdefault('corrections',[])
    if correction_proof() not in corrections:corrections.append(correction_proof())
    conflict={'status':'open','retained_ordinal':3,'official_ordinal':2,'official_key_verified':False,
        'user_personally_verified':True,'user_decision':'retain_3','question_number_pdf_page':10,'answer_pdf_page':11,
        'key_pdf_sha256':KEY_SHA,'independent_expert_confirmation':False,'note':NOTE53}
    q=payloads['53:37'];assert q['correct_ordinal']==3
    q['answer_evidence']['source_discrepancy']=conflict
    q['official_key_2025_verified']=False
    q['quality']['source_discrepancy']=conflict
    return payloads


def apply_in(c,*,expected_database):
    """Used by production and disposable regression tests, never other keys."""
    if c.execute('SELECT current_database() name').fetchone()['name']!=expected_database:raise ValueError('Unexpected database')
    with c.transaction():
        c.execute("SET LOCAL lock_timeout='5s'")
        c.execute('LOCK TABLE answer_option IN ACCESS EXCLUSIVE MODE')
        before=snapshots(c)
        assert before['53:37']['options'][2]['is_correct']
        old=[o['ordinal'] for o in before['56:17']['options'] if o['is_correct']]
        if old==[1]:return {'already_applied':True,'questions':before}
        assert old==[4]
        personal_before={t:table_digest(c,t) for t in PERSONAL}
        other=table_digest(c,'answer_option','WHERE question_id<>2270')
        rows=c.execute('SELECT source_key,payload FROM bank_record_review WHERE question_id=ANY(%s) FOR UPDATE',(list(QIDS),)).fetchall()
        payloads=update_payloads({r['source_key']:r['payload'] for r in rows})
        previous={table:c.execute(sql.SQL('SELECT * FROM {} WHERE question_id=2270').format(sql.Identifier(table))).fetchall()
            for table in ('question_rule_review','regulation_question')}
        guard=c.execute("SELECT tgenabled FROM pg_trigger WHERE tgname='immutable_option' AND tgrelid='answer_option'::regclass").fetchone()
        assert guard['tgenabled']=='O'
        c.execute('ALTER TABLE answer_option DISABLE TRIGGER immutable_option')
        # The partial unique index is immediate: clear the old flag before
        # setting the new one. Both changes and guard restoration are atomic.
        assert c.execute('UPDATE answer_option SET is_correct=false WHERE question_id=2270 AND ordinal=4 AND is_correct').rowcount==1
        assert c.execute('UPDATE answer_option SET is_correct=true WHERE question_id=2270 AND ordinal=1 AND NOT is_correct').rowcount==1
        c.execute('SET CONSTRAINTS ALL IMMEDIATE')
        c.execute('ALTER TABLE answer_option ENABLE TRIGGER immutable_option')
        for key,payload in payloads.items():
            assert c.execute('UPDATE bank_record_review SET payload=%s,updated_at=clock_timestamp() WHERE source_key=%s',
                (Jsonb(payload),key)).rowcount==1
        current=snapshots(c)
        rules=c.execute('''SELECT b.*,r.source_url AS revision_url FROM regulation_block b
            JOIN regulation_revision r ON r.id=b.revision_id WHERE r.is_current
            AND b.locator=ANY(%s) ORDER BY b.position''',(['n645','n646','n648','n649'],)).fetchall()
        assert len(rules)==4 and rules[0]['number']=='19.1'
        links=[{'locator':b['locator'],'sha256':text_sha(b['body']),'priority':i,
                'application_sha256':text_sha(APPLICATION if i==1 else '')} for i,b in enumerate(rules,1)]
        evidence={'method':'content_review','reviewer':'codex-direct-source-review-with-user-key-confirmation',
            'question_and_all_options_read':True,'images_reviewed':True,'links':links,
            'independent_expert_confirmation':False,'user_key_decision':correction_proof(),
            'previous_review_backup':rel(OUT/'before-state.json'),
            'rationale':'Зіставлено весь пункт 19.1, умову про темну пору доби, усі варіанти та оригінальний PDF. Вимога і умови дозволу протитуманних розмежовані.'}
        c.execute('''UPDATE regulation_question SET review_status='candidate',question_sha256=%s,
            evidence=evidence||%s,reviewed_at=NULL WHERE question_id=2270''',
            (current['56:17']['sha256'],Jsonb({'superseded_by_authorized_correction':True,'note':NOTE56})))
        for i,b in enumerate(rules,1):
            assert c.execute('''UPDATE regulation_question SET review_status='verified',priority=%s,application_text=%s,
                question_sha256=%s,block_sha256=%s,evidence=%s,reviewed_at=clock_timestamp()
                WHERE question_id=2270 AND block_id=%s AND revision_id=%s''',
                (i,APPLICATION if i==1 else '',current['56:17']['sha256'],text_sha(b['body']),Jsonb(evidence),b['id'],b['revision_id'])).rowcount==1
        assert c.execute('''UPDATE question_rule_review SET status='verified',rationale=%s,question_sha256=%s,
            evidence=%s,reviewed_at=clock_timestamp() WHERE question_id=2270 AND revision_id=%s''',
            (evidence['rationale']+' '+NOTE56,current['56:17']['sha256'],Jsonb(evidence),rules[0]['revision_id'])).rowcount==1
        # 53:37 keeps its prior unpublished technical explanation. The explicit
        # user decision does not fabricate independent source verification.
        assert c.execute('''UPDATE question_explanation SET review_notes=%s,evidence=evidence||%s,
            updated_at=clock_timestamp() WHERE question_id=2181''',
            (NOTE53,Jsonb({'source_discrepancy':payloads['53:37']['answer_evidence']['source_discrepancy']}))).rowcount==1
        assert current['53:37']==before['53:37'] and current['56:17']['options'][0]['is_correct']
        assert table_digest(c,'answer_option','WHERE question_id<>2270')==other
        assert personal_before=={t:table_digest(c,t) for t in PERSONAL},'Historical or personal data changed'
        assert c.execute("SELECT tgenabled FROM pg_trigger WHERE tgname='immutable_option' AND tgrelid='answer_option'::regclass").fetchone()['tgenabled']=='O'
        return {'questions':current,'payloads':payloads,'previous_rule_review':previous,
            'personal_before':personal_before,'personal_after':personal_before,'other_answer_rows_unchanged':True,
            'historical_results_recalculated':False,'immutable_guard_reenabled':True,'proof':correction_proof()}


def apply():
    info=read(OUT/'backup.json')
    assert sha(ROOT/info['database']['path'])==info['database']['sha256']
    assert sha(OUT/'before-state.json')==info['state_sha256']
    for name,digest in [('official-answers.pdf',KEY_SHA),('official-questions.pdf',QUESTION_SHA)]:
        assert sha(ROOT/'database/generated/official-key-comparison/20261116'/name)==digest
    with ProjectPostgres().connect() as c:result=apply_in(c,expected_database='degree_pdr_ai')
    if not result.get('already_applied'):write(OUT/'database-correction.json',result)
    print('56:17 = 1; 53:37 = 3, official discrepancy remains open; historical rows unchanged.',flush=True)


def refresh():
    """Refresh current artifacts only; raw sources and historical evidence stay immutable."""
    correction=read(OUT/'database-correction.json');payloads=correction['payloads'];questions=correction['questions']
    backup_info=read(OUT/'backup.json');backed={r['path']:r for r in backup_info['derived_files']}
    # Older backup manifests may predate these report paths; preserve them
    # before the first refresh as well, never overwrite the prior copies.
    for path in derived_paths():
        if rel(path) not in backed:
            target=OUT/'derived-before'/path.relative_to(ROOT);target.parent.mkdir(parents=True,exist_ok=True)
            if not target.exists():shutil.copy2(path,target)
            backup_info['derived_files'].append({'path':rel(path),'backup_path':rel(target),'sha256':sha(target)})
    write(OUT/'backup.json',backup_info)
    for name in ('bank.json','confirmed.json'):
        path=FINAL/name;data=read(path)
        for i,q in enumerate(data['records']):
            if q['source_key'] in payloads:data['records'][i]=payloads[q['source_key']]
        write(path,data)
    path=FINAL/'import-bundle.json';data=read(path)
    for row in data['records']:
        if row['source_key'] in payloads:row['payload']=payloads[row['source_key']]
    data['input_bank_sha256']=sha(FINAL/'bank.json')
    data['bundle_sha256']=fingerprint({k:v for k,v in data.items() if k not in ('bundle_sha256','input_bank','input_bank_sha256')})
    write(path,data)
    path=FINAL/'postgres-projection.json';data=read(path)
    qid=next(q['id'] for q in data['tables']['question'] if q['source_key']=='56:17')
    for option in data['tables']['answer_option']:
        if option['question_id']==qid:option['is_correct']=option['ordinal']==1
    write(path,data)
    for section in ('53','56'):
        path=FINAL/f'review-workstation/sections/{section}.json';data=read(path)
        for row in data['records']:
            if row['source_key'] in payloads:
                row['record']=payloads[row['source_key']]
                if 'payload' in row:row['payload']=payloads[row['source_key']]
        write(path,data)
    for name in ('checksums.json','artifact-checksums.json'):
        path=FINAL/name;data=read(path)
        for key in data:
            if (FINAL/key).is_file():data[key]=sha(FINAL/key)
        write(path,data)
    from category_postgres_importer import validate_bundle
    validate_bundle(read(FINAL/'import-bundle.json'))
    from expert_review import current_state,serial,readonly_cells
    from question_rule_backup import canonical
    with ProjectPostgres().connect() as c,c.transaction():
        c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        revision=c.execute('SELECT id FROM regulation_revision WHERE is_current').fetchone()['id']
        states={key:current_state(c,qid,revision) for key,qid in [('53:37',2181),('56:17',2270)]}
    base=ROOT/'database/generated/expert-review/20261114';teacher=base/'teacher'
    path=teacher/'registry.json';data=read(path);updated={}
    for row in data['records']:
        key=row['question']['source_key']
        if key not in payloads:continue
        row['question']=questions[key];row['state']=states[key]
        row['state_sha256']=text_sha(canonical(states[key]));row['reason']=NOTE56 if key=='56:17' else NOTE53
        row['user_key_decision']=correction_proof() if key=='56:17' else payloads[key]['answer_evidence']['source_discrepancy']
        if key=='56:17':
            row['proposed_explanation']=APPLICATION
            row['risk']={'classification':'resolved_user_authorized_key_correction','key_ordinal':1,'detail':NOTE56,
                         'independent_expert_confirmation':False}
        else:row['risk']={'classification':'open_official_pdf_discrepancy','key_ordinal':3,'official_ordinal':2,
                         'detail':NOTE53,'official_key_verified':False}
        updated[row['question']['id']]=row
    write(path,data);(teacher/'registry.sha256').write_text(sha(path)+'\n',encoding='utf8')
    path=teacher/'decisions.csv'
    with path.open(encoding='utf-8-sig',newline='') as f:
        reader=csv.DictReader(f,delimiter=';');fields=reader.fieldnames;rows=list(reader)
    for row in rows:
        if int(row['question_id']) in updated:row.update(readonly_cells(updated[int(row['question_id'])]))
    with path.open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.DictWriter(f,fields,delimiter=';');writer.writeheader();writer.writerows(rows)
    path=teacher/'register.md';text=path.read_text(encoding='utf8')
    for qid,note in [(2181,NOTE53),(2270,NOTE56)]:
        start=text.index(f'<a id="q-{qid}"></a>');end=text.find('<a id=',start+1);end=len(text) if end<0 else end
        part=text[start:end]
        if qid==2270:part=part.replace('**Збережений ключ:** 4.','**Збережений ключ:** 1.')
        if note not in part:part+='\n**Рішення користувача:** '+note+'\n\n'
        text=text[:start]+part+text[end:]
    path.write_text(text,encoding='utf8')
    path=teacher/'risk-cases.md';text=path.read_text(encoding='utf8')
    for note in (NOTE56,NOTE53):
        if note not in text:text+='\n\n'+note+'\n'
    path.write_text(text,encoding='utf8')
    folder=base/'interactive-review';path=folder/'questions.json';data=read(path);previous_dataset=data['dataset_id'];migrations=[]
    for q in data['questions']:
        if q['id'] not in updated:continue
        row=updated[q['id']];key=q['source_key'];old=q['question_sha256']
        q['options']=questions[key]['options'];q['question_sha256']=questions[key]['sha256'];q['state_sha256']=row['state_sha256']
        q['reason']=row['reason'];q['risk']=row['risk'];q['user_key_decision']=row['user_key_decision']
        if key=='56:17':
            q['current']={'text':APPLICATION,'published':True};q['proposal']={'text':APPLICATION,'note':NOTE56,'complete':True}
        else:q['proposal']['note']=NOTE53
        migrations.append({'question_id':q['id'],'old_question_sha256':old,'new_question_sha256':q['question_sha256']})
    data['dataset_id']=text_sha(json.dumps({k:v for k,v in data.items() if k!='dataset_id'},ensure_ascii=False,sort_keys=True))
    write(path,data)
    html=(folder/'index.html').read_text(encoding='utf8');match=re.search(r'(<script id="review-data" type="application/json">)(.*?)(</script>)',html,re.S)
    assert match
    encoded=json.dumps(data,ensure_ascii=False,separators=(',',':')).replace('<','\\u003c')
    (folder/'index.html').write_text(html[:match.start(2)]+encoded+html[match.end(2):],encoding='utf8')
    if previous_dataset!=data['dataset_id'] and not (OUT/'review-dataset-migration.json').exists():
        write(OUT/'review-dataset-migration.json',{'previous_dataset_id':previous_dataset,'new_dataset_id':data['dataset_id'],
            'changed_cards':migrations,'other_cards_unchanged':466,'prior_browser_storage_deleted':False,
            'note':'Попередні локальні експертні рішення залишено без змін у старому dataset_id; не переносити погодження двох оновлених карток мовчки.'})
    with zipfile.ZipFile(base/'interactive-review.zip','w',zipfile.ZIP_DEFLATED) as z:
        for p in folder.rglob('*'):
            if p.is_file():z.write(p,p.relative_to(base).as_posix())
    archive=teacher/'teacher.rar'
    if archive.exists() and archive.read_bytes()[:4].startswith(b'PK'):
        with zipfile.ZipFile(archive,'w',zipfile.ZIP_DEFLATED) as z:
            for p in teacher.rglob('*'):
                if p.is_file() and p!=archive:z.write(p,p.relative_to(teacher).as_posix())
    elif archive.exists():(teacher/'ARCHIVE-UPDATE.md').write_text('Історичний RAR не перезаписано. Чинні ключі 56:17=1 та 53:37=3 див. register.md; старий архів містить попередній стан.\n',encoding='utf8')
    # Offline annotations are proposals/history, never a public source of keys.
    from backend.app.question_review import content_fingerprint
    path=ROOT/'backend/app/data/answer-key-review.json';data=read(path)
    q=questions['56:17'];case=data['cases']['56:17'];case.update(expected_saved_ordinal=1,proposed_ordinal=1,
        status='corrected_key_error',reason=NOTE56,content_sha256=content_fingerprint(q['body'],q['options'],[]))
    q=questions['53:37'];data['cases']['53:37']={'expected_saved_ordinal':3,'proposed_ordinal':None,
        'status':'open_official_pdf_discrepancy','reason':NOTE53,'official_ordinal':2,'official_key_verified':False,
        'reviewed_at':'2026-11-16','independent_expert_confirmation':False,'sources':[],
        'content_sha256':content_fingerprint(q['body'],q['options'],[])}
    write(path,data)
    write(OUT/'derived-refresh.json',{'refreshed':True,'validated_import_bundle':True,
        'keys':{'53:37':3,'56:17':1},'open_official_discrepancy':'53:37','expert_cards_updated':2,
        'historical_results_recalculated':False,'raw_pdf_and_original_review_events_changed':False,
        'current_artifacts':[{'path':rel(p),'sha256':sha(p)} for p in derived_paths()]})
    print('Canonical bank, import bundle, reviewer registries/HTML/archives and offline annotations refreshed.',flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--backup',action='store_true');p.add_argument('--apply',action='store_true');p.add_argument('--refresh',action='store_true');args=p.parse_args()
    if args.backup:backup()
    if args.apply:apply()
    if args.refresh:refresh()
