"""Back up rule correspondences and rehearse restoration in temporary tables.

Never replaces live correspondences. A restore rehearsal uses a private
transaction and temporary table copies, including CHECK/UNIQUE constraints
and foreign keys to temporary copies of the unchanged normative/question bank.
"""
import argparse,hashlib,json,re,sys
from datetime import datetime,timezone
from pathlib import Path
from psycopg import sql
from psycopg.types.json import Jsonb
from local_postgres import ProjectPostgres

ROOT=Path(__file__).resolve().parents[2]
TABLES=('question_rule_review','regulation_question')

def canonical(value):return json.dumps(value,ensure_ascii=False,sort_keys=True,default=str)
def digest(rows):return hashlib.sha256('\n'.join(sorted(canonical(r) for r in rows)).encode()).hexdigest()
def local_path(value):
    path=Path(value).resolve()
    if not path.is_relative_to(ROOT/'database/generated'):raise ValueError('Backup must stay under ignored database/generated/')
    return path

def backup(c,include_external=False):
    with c.transaction():
        c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        revision=c.execute('SELECT * FROM regulation_revision WHERE is_current').fetchone()
        tables={}
        for table in TABLES+(('question_explanation',) if include_external else ()):
            columns=c.execute('''SELECT column_name,data_type,udt_name,is_nullable,column_default FROM information_schema.columns
                WHERE table_schema='public' AND table_name=%s ORDER BY ordinal_position''',(table,)).fetchall()
            constraints=c.execute('''SELECT conname,contype,pg_get_constraintdef(oid) definition FROM pg_constraint
                WHERE conrelid=%s::regclass ORDER BY conname''',(table,)).fetchall()
            rows=c.execute(sql.SQL('SELECT * FROM public.{}').format(sql.Identifier(table))).fetchall()
            tables[table]={'columns':columns,'constraints':constraints,'rows':rows,'row_count':len(rows),'sha256':digest(rows)}
        return {'format':'pdr-rule-backup/1','created_at':datetime.now(timezone.utc).isoformat(),
            'revision':revision,'tables':tables}

def rehearse(c,bundle):
    if bundle.get('format')!='pdr-rule-backup/1' or set(bundle['tables']) not in (set(TABLES),set(TABLES)|{'question_explanation'}):raise ValueError('Unexpected backup format')
    tables=TABLES+(('question_explanation',) if 'question_explanation' in bundle['tables'] else ())
    revision=c.execute('SELECT * FROM regulation_revision WHERE id=%s',(bundle['revision']['id'],)).fetchone()
    if not revision or revision['source_sha256']!=bundle['revision']['source_sha256']:raise ValueError('Backup normative revision is absent or changed')
    result={}
    with c.transaction(force_rollback=True):
        # PostgreSQL temporary foreign keys can reference only temporary tables.
        # Clone the small immutable FK targets into this connection as well.
        for target in ('learning_question_ref','regulation_revision','regulation_block'):
            c.execute(sql.SQL('CREATE TEMP TABLE {} (LIKE public.{} INCLUDING ALL) ON COMMIT DROP').format(sql.Identifier(target),sql.Identifier(target)))
            c.execute(sql.SQL('INSERT INTO pg_temp.{} OVERRIDING SYSTEM VALUE SELECT * FROM public.{}').format(sql.Identifier(target),sql.Identifier(target)))
        for table in tables:
            saved=bundle['tables'][table];rows=saved['rows']
            if len(rows)!=saved['row_count'] or digest(rows)!=saved['sha256']:raise ValueError('Backup integrity check failed')
            name='restore_check_'+table
            c.execute(sql.SQL('CREATE TEMP TABLE {} (LIKE public.{} INCLUDING ALL) ON COMMIT DROP').format(sql.Identifier(name),sql.Identifier(table)))
            columns=[r['column_name'] for r in saved['columns']]
            current=[r['column_name'] for r in c.execute('''SELECT column_name FROM information_schema.columns
                WHERE table_schema='public' AND table_name=%s ORDER BY ordinal_position''',(table,))]
            if columns!=current:raise ValueError('Backup schema no longer matches')
            # Re-add actual foreign keys, omitted by CREATE TABLE LIKE.
            for i,constraint in enumerate(saved['constraints']):
                if constraint['contype']=='f':
                    definition,n=re.subn(r'REFERENCES (?:public\.)?(learning_question_ref|regulation_block|regulation_revision)(?=\()',r'REFERENCES pg_temp.\1',constraint['definition'])
                    if n!=1:raise ValueError('Unexpected foreign key target in restore rehearsal')
                    c.execute(sql.SQL('ALTER TABLE {} ADD CONSTRAINT {} ').format(sql.Identifier(name),sql.Identifier('fk_restore_'+str(i)))+sql.SQL(definition))
            cols=sql.SQL(',').join(map(sql.Identifier,columns))
            c.execute(sql.SQL('INSERT INTO {} ({}) OVERRIDING SYSTEM VALUE SELECT {} FROM jsonb_populate_recordset(NULL::public.{},%s)').format(
                sql.Identifier(name),cols,cols,sql.Identifier(table)),(Jsonb(json.loads(canonical(rows))),))
            restored=c.execute(sql.SQL('SELECT * FROM {}').format(sql.Identifier(name))).fetchall()
            if digest(restored)!=saved['sha256']:raise ValueError('Restored rows differ from backup')
            result[table]={'restored_rows':len(restored),'sha256_matches':True,'check_unique_and_foreign_keys_passed':True}
    return {'passed':True,'restoration_target':'connection-local temporary tables, rolled back','live_tables_replaced':False,'tables':result}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',required=True);p.add_argument('--include-external',action='store_true');args=p.parse_args();path=local_path(args.output)
    path.parent.mkdir(parents=True,exist_ok=True)
    with ProjectPostgres().connect() as c:
        bundle=backup(c,args.include_external)
        with path.open('x',encoding='utf8') as f:json.dump(bundle,f,ensure_ascii=False,indent=2,default=str)
        # Read the saved file back: validate the actual artifact, not an in-memory copy.
        saved=json.loads(path.read_text(encoding='utf8'));c.execute('SET default_transaction_read_only=off')
        report=rehearse(c,saved)
        report['backup_file_sha256']=hashlib.sha256(path.read_bytes()).hexdigest()
        report_path=path.with_suffix('.restore-check.json')
        with report_path.open('x',encoding='utf8') as f:json.dump(report,f,ensure_ascii=False,indent=2)
        print(json.dumps(report))

if __name__=='__main__':main()
