"""Two owner-requested learner explanations; no answer keys or learner writes.

Run without flags to inspect the plan; --apply makes a verified full backup
first. apply_content() also supports the explicitly isolated reference DB.
"""
import argparse
import copy
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from psycopg.types.json import Jsonb

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from backend.app.explanations import ExplanationStore, question_snapshot, text_sha
from backend.app.explanation_illustrations import proof_sha
from local_postgres import ProjectPostgres, OWNER, clean_environment
from review_publication import fingerprints, sha, write

OUT=ROOT/'database/generated/explanation-quality/20261118'
SOURCE='https://zakon.rada.gov.ua/laws/show/1306-2001-%D0%BF/print'
TEXTS={
    '8.1:50': '''Згідно з пунктом 11.12 ПДР України, після повороту на дорогу з реверсивною смугою перестроюватися на неї можна тільки після проїзду реверсивного світлофора з дозволеним сигналом. Крім того, потрібно дотримуватися вимог пунктів 11.2, 11.5 та 11.6 щодо розташування транспортних засобів на дорозі.

На малюнку пунктирна траєкторія сірого автомобіля починає відхилятися ліворуч до реверсивної смуги ще до проїзду світлофора, розміщеного попереду. Отже, водій починає перестроювання зарано. Навіть якщо попереду видно зелену стрілку над потрібною смугою, це не дозволяє починати такий маневр до проїзду світлофора.

Тінь конструкції світлофора на покритті допомагає зорієнтуватися в розташуванні світлофора відносно намальованої траєкторії. Це лише візуальний орієнтир на ілюстрації: тінь не є дорожньою розміткою чи юридичною межею. У реальному русі визначальними є сам світлофор, його сигнал і положення автомобіля, а не місце падіння тіні.

Пункт 8.7.4 пояснює значення реверсивних сигналів: червоний Х забороняє рух по смузі під ним, зелена стрілка вниз дозволяє його. Але дозволений сигнал не скасовує порядку в’їзду, встановленого пунктом 11.12.

Отже, правильна відповідь — №1 «Заборонено», оскільки показана траєкторія передбачає початок перестроювання до проїзду реверсивного світлофора.''',
    '1:17': '''Згідно з пунктом 1.10 ПДР України, особа, яка веде мопед, прирівнюється до пішохода. Пішохідна доріжка за визначенням призначена саме для руху пішоходів.

Слово «ведуть» у цьому запитанні означає, що люди йдуть пішки поруч із мопедом, тримаючи та перекочуючи його. Вони не їдуть на мопеді. Наявність мопеда поруч не позбавляє їх статусу пішоходів; натомість людина, яка їде на ньому, є водієм, і це вже інша ситуація.

Пункт 4.1 зобов’язує пішоходів користуватися тротуарами та пішохідними доріжками і триматися правого боку. Тому цим шляхом можуть рухатися й особи, які ведуть мопед. Дозвіл іти поруч із мопедом не означає дозволу їхати ним пішохідною доріжкою.

Отже, правильна відповідь — №1 «Так, призначена», оскільки особи, які ведуть мопед пішки, за ПДР є пішоходами.'''
}
POINTS={'8.1:50':[(11,'11.12'),(8,'8.7.4')],
        '1:17':[(1,'n1346'),(1,'n1349'),(4,'4.1')]}


def plan(c):
    revision=c.execute('SELECT * FROM regulation_revision WHERE is_current').fetchone()
    result=[]
    for key,text in TEXTS.items():
        q=c.execute('SELECT id FROM practice_question WHERE source_key=%s',(key,)).fetchone()
        snapshot=question_snapshot(c,q['id'])
        assert next(o['ordinal'] for o in snapshot['options'] if o['is_correct'])==1
        assert not c.execute('SELECT 1 FROM question_explanation WHERE question_id=%s',(q['id'],)).fetchone(), 'Do not override another publication'
        review=c.execute('SELECT * FROM question_rule_review WHERE question_id=%s AND revision_id=%s',(q['id'],revision['id'])).fetchone()
        assert review['status']=='verified' and review['question_sha256']==snapshot['sha256']
        links=[]
        for priority,(section,code) in enumerate(POINTS[key],1):
            rows=c.execute('''SELECT b.* FROM regulation_block b JOIN regulation_section s ON s.id=b.section_id
                WHERE b.revision_id=%s AND s.number=%s AND (b.number=%s OR b.locator=%s)''',
                (revision['id'],section,code,code)).fetchall()
            assert len(rows)==1,(key,code)
            b=rows[0]
            links.append({'block_id':b['id'],'locator':b['locator'],'priority':priority,
                'sha256':text_sha(b['body']),'application_text':text if priority==1 else ''})
        existing=c.execute('SELECT block_id FROM regulation_question WHERE question_id=%s AND revision_id=%s',
                           (q['id'],revision['id'])).fetchall()
        assert {r['block_id'] for r in existing}<={r['block_id'] for r in links},'Do not remove existing links'
        result.append({'question':snapshot,'review':review,'links':links,'revision_id':revision['id']})
    return result


def apply_content(c):
    """Caller owns transaction; idempotent updates, unchanged artwork and video links."""
    records=plan(c)
    now=datetime.now(timezone.utc)
    for item in records:
        question=item['question'];qid=question['id'];links=item['links'];old=item['review']
        evidence=copy.deepcopy(old['evidence'])
        evidence.pop('author_note',None)  # These two are ordinary, norm-supported explanations.
        evidence['links']=[{'locator':r['locator'],'sha256':r['sha256'],'priority':r['priority'],
            'application_sha256':text_sha(r['application_text'])} for r in links]
        evidence.update(method='content_review',reviewer='codex:owner-requested-explanation-quality-20261118',
            rationale='Розібрано запитання, всі варіанти та оригінальну ілюстрацію, якщо вона є; додано конкретне застосування ПДР без зміни ключа.',
            images_reviewed=True)
        for r in links:
            existing=c.execute('SELECT * FROM regulation_question WHERE question_id=%s AND block_id=%s',
                (qid,r['block_id'])).fetchone()
            if existing and existing['application_text']==r['application_text'] and existing['priority']==r['priority'] and existing['evidence']==evidence:continue
            c.execute('''INSERT INTO regulation_question(question_id,block_id,review_status,evidence,revision_id,
                priority,application_text,question_sha256,block_sha256,source_url,reviewed_at)
                VALUES (%s,%s,'verified',%s,%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT(question_id,block_id) DO UPDATE SET review_status=excluded.review_status,
                evidence=excluded.evidence,revision_id=excluded.revision_id,priority=excluded.priority,
                application_text=excluded.application_text,question_sha256=excluded.question_sha256,
                block_sha256=excluded.block_sha256,source_url=excluded.source_url,reviewed_at=excluded.reviewed_at''',
                (qid,r['block_id'],Jsonb(evidence),item['revision_id'],r['priority'],r['application_text'],
                 question['sha256'],r['sha256'],SOURCE,now))
            # Existing manually selected artwork remains attached to the same
            # question/block/image. Refresh only its proof of the learner prose.
            c.execute('''UPDATE explanation_illustration SET review_sha256=%s,application_sha256=%s
                WHERE question_id=%s AND block_id=%s AND review_status='verified' AND review_sha256=%s
                AND question_sha256=%s AND block_sha256=%s''',
                (proof_sha(evidence),text_sha(r['application_text']),qid,r['block_id'],proof_sha(old['evidence']),question['sha256'],r['sha256']))
        if old['evidence']!=evidence:
            c.execute('''UPDATE question_rule_review SET evidence=%s,rationale=%s,reviewed_at=%s
                WHERE question_id=%s AND revision_id=%s''',
                (Jsonb(evidence),evidence['rationale'],now,qid,item['revision_id']))
    return [r['question']['source_key'] for r in records]


def audit(c):
    result=[]
    for key,text in TEXTS.items():
        qid=c.execute('SELECT id FROM practice_question WHERE source_key=%s',(key,)).fetchone()['id']
        # Read only the authorized content implementation; no run/profile creation.
        store=ExplanationStore.__new__(ExplanationStore)
        payload=store._read_existing(c,question_snapshot(c,qid),'audit-no-run')
        assert payload['status']=='ready'
        assert '\n\n'.join(r['application_text'] for r in payload['rules']).strip()==text
        assert not payload.get('author_note')
        result.append({'source_key':key,'question_id':qid,'status':payload['status'],
            'points':[r['point_code'] for r in payload['rules']],
            'illustrations':len(payload.get('illustrations',[])),'videos':len(payload.get('videos',[])),
            'text_sha256':text_sha(text)})
    return result


def backup(db):
    folder=OUT/'backup';folder.mkdir(parents=True,exist_ok=True)
    manifest=folder/'manifest.json'
    if manifest.exists():
        saved=json.loads(manifest.read_text(encoding='utf8'))
        assert sha(folder/'database.dump')==saved['sha256']
        return
    env=clean_environment();env['PGPASSFILE']=str(db.root/'owner.pgpass')
    binary=Path(db.settings()['bin']);dump=folder/'database.dump'
    subprocess.run([str(binary/'pg_dump.exe'),'-h','127.0.0.1','-p','55432','-U',OWNER,
        '-d',db.connection_args()['dbname'],'--no-password','-Fc','--no-owner','--no-acl','-f',str(dump)],
        env=env,check=True,capture_output=True,timeout=180)
    subprocess.run([str(binary/'pg_restore.exe'),'--list',str(dump)],env=env,check=True,capture_output=True,timeout=30)
    with db.connect() as c:
        write(folder/'before.json',plan(c));write(folder/'table-fingerprints.json',fingerprints(c))
    write(manifest,{'created_at':datetime.now(timezone.utc).isoformat(),'sha256':sha(dump),'bytes':dump.stat().st_size,'archive_list_verified':True})


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--apply',action='store_true');args=parser.parse_args()
    db=ProjectPostgres()
    if args.apply:
        backup(db)
        with db.connect() as c:
            with c.transaction():
                c.execute('SELECT pg_advisory_xact_lock(173742119)')
                keys=apply_content(c)
            report={'questions':audit(c),'tables_changed':[]}
            before=json.loads((OUT/'backup/table-fingerprints.json').read_text(encoding='utf8'))
            after=fingerprints(c)
            report['tables_changed']=[t for t in before if before[t]!=after[t]]
            report['unexpected_table_changes']=[t for t in report['tables_changed'] if t not in ('regulation_question','question_rule_review','explanation_illustration')]
            write(OUT/'publication-report.json',report)
            print(json.dumps(report,ensure_ascii=False,indent=2))
    else:
        with db.connect() as c:
            print(json.dumps([{'key':r['question']['source_key'],'text':TEXTS[r['question']['source_key']],
                'locators':[l['locator'] for l in r['links']]} for r in plan(c)],ensure_ascii=False,indent=2))
