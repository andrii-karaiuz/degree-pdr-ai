"""Explicit one-time local access reset, guarded by a verified full backup and safety checks."""
import hashlib
import json
import sys
from pathlib import Path

from psycopg.types.json import Jsonb

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from local_postgres import ProjectPostgres
from author_note_publication import table_fingerprints

EVENT='one_time_test_access_cleanup'


def reset_accesses(conn,actor,backup,checksum):
    """Caller owns the transaction and verified backup; no TRUNCATE or cascading deletes."""
    # Matches the account -> code -> student lock order used by activation.
    conn.execute('LOCK TABLE learner_account IN EXCLUSIVE MODE')
    conn.execute('LOCK TABLE school_activation_code,school_student,account_audit IN ACCESS EXCLUSIVE MODE')
    if conn.execute('SELECT 1 FROM account_audit WHERE action=%s',(EVENT,)).fetchone():
        raise ValueError('This one-time cleanup was already performed; refusing to reset numbering again.')
    blockers=conn.execute('''SELECT number FROM school_student WHERE account_id IS NOT NULL OR activated_at IS NOT NULL
        UNION SELECT student_number FROM school_activation_code WHERE redeemed_by IS NOT NULL OR redeemed_at IS NOT NULL''').fetchall()
    if blockers:
        raise ValueError('Cleanup blocked: activated/account-linked record numbers '+', '.join(str(r['number']) for r in blockers))
    if conn.execute('''SELECT 1 FROM learner_account WHERE school_access
        AND (school_until IS NULL OR school_until>now()) LIMIT 1''').fetchone():
        raise ValueError('Cleanup blocked: a current paid access exists. No changes applied.')
    admin=conn.execute('''SELECT i.subject FROM learner_account a JOIN account_identity i ON i.account_id=a.id
        AND i.provider='email' WHERE a.id=%s AND a.role='admin' ''',(actor,)).fetchone()
    if not admin:raise ValueError('An explicitly verified administrator is required.')
    students=conn.execute('SELECT count(*) AS n FROM school_student').fetchone()['n']
    codes=conn.execute('SELECT count(*) AS n FROM school_activation_code').fetchone()['n']
    audits=conn.execute('''DELETE FROM account_audit WHERE student_number IS NOT NULL
        OR object_id IN (SELECT id FROM school_activation_code)
        OR action IN ('codes_issued','code_issued','code_revoked','code_viewed','student_created','student_updated',
                      'student_archive','student_restore','student_delete','bulk_access_delete','bulk_access_archive')''').rowcount
    conn.execute('DELETE FROM school_activation_code')
    conn.execute('DELETE FROM school_student')
    # Transactional restart of this identity only. Never reset accounts or audit identities.
    conn.execute('ALTER TABLE school_student ALTER COLUMN number RESTART WITH 1')
    details={'deleted_codes':codes,'deleted_records':students,'archived_audit_events':audits,
             'backup':str(backup),'backup_sha256':checksum,'next_number':1,
             'normal_numbering':'monotonic identity; no subsequent reuse'}
    conn.execute('''INSERT INTO account_audit(action,actor_id,actor_email,reason,affected_accounts,details)
        VALUES(%s,%s,%s,%s,%s,%s)''',(EVENT,actor,admin['subject'],
        'Одноразове очищення неактивованих тестових доступів за прямою вказівкою власника; попередні події збережено в резервній копії',
        students,Jsonb(details)))
    return details


def main():
    # Intentionally no generic reset endpoint or scheduled operation.
    if sys.argv[1:]!=['--execute-authorized-once']:
        raise SystemExit('Use --execute-authorized-once only for the explicitly authorized one-time cleanup.')
    folder=Path((ROOT/'database/generated/account-checks/access-reset-backup-path.txt').read_text(encoding='utf-8'))
    private=(ROOT/'database/data/degree-pdr-ai-local/account-backups').resolve()
    if not folder.resolve().is_relative_to(private):raise ValueError('Unexpected backup directory')
    dump=folder/'before-reset.dump'
    with dump.open('rb') as stream:checksum=hashlib.file_digest(stream,'sha256').hexdigest()
    if (folder/'archive.sha256').read_text().split()[0]!=checksum:raise ValueError('Backup checksum mismatch')
    if (folder/'cleanup-result.json').exists():raise ValueError('Cleanup receipt already exists')
    db=ProjectPostgres()
    with db.connect() as conn,conn.transaction():
        before=table_fingerprints(conn)
        admin=conn.execute('''SELECT a.id FROM learner_account a JOIN account_identity i ON i.account_id=a.id
            WHERE i.provider='email' AND i.subject='admin@example.test' AND a.role='admin' ''').fetchone()
        if not admin:raise ValueError('Expected administrator not found')
        result=reset_accesses(conn,admin['id'],dump,checksum)
        after=table_fingerprints(conn)
        allowed={'school_student','school_activation_code','account_audit'}
        changed=[table for table in before if before[table]!=after[table] and table not in allowed]
        if changed:raise ValueError('Protected tables changed; rolling back: '+str(changed))
        seq=conn.execute('SELECT last_value,is_called FROM school_student_number_seq').fetchone()
        assert seq=={'last_value':1,'is_called':False}
        result['protected_tables_unchanged']=len(before)-len(allowed)
    (folder/'cleanup-result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(result,ensure_ascii=False))


if __name__=='__main__':main()
