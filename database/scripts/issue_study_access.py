"""Issue the local pilot roster's passwords to a private XLSX workbook."""
import argparse
import os
from pathlib import Path
import re
import secrets
import sys

import httpx
import psycopg
from psycopg.rows import dict_row

from migrate_study_pilot import DATABASE, OWNER, ROOT, checked_backup, fingerprints
from local_postgres import ProjectPostgres
from backend.app.accounts import (ACTIVE_PRO_SQL, DEVICE_COOKIE, check_password,
                                  digest, lock_accounts, revoke_device)
from backend.app.study_pilot import (PILOT_PASSWORD_ALPHABET, set_participant_password,
                                     temporary_password)
from backend.app.password_login_limit import RESET_SQL


ALIASES=tuple(f'test{i}' for i in range(1,19))
HEADER=("Ім'я",'Логін','Пароль')
FILENAME='study_participants_access.xlsx'
ROTATION_STAGING='.'+FILENAME+'.rotation.pending'
ROTATED_PASSWORD=re.compile(r'retset[0-9]{2}')


def workbook_rows(path, *, rotated=False):
    from openpyxl import load_workbook
    with path.open('rb') as file:
        workbook=load_workbook(file,read_only=True)
        try:
            if len(workbook.worksheets)!=1:
                raise ValueError('Expected one worksheet')
            header,*rows=workbook.active.values
        finally:
            workbook.close()
    if header!=HEADER or len(rows)!=18 or any(len(row)!=3 for row in rows) or tuple(row[1] for row in rows)!=ALIASES:
        raise ValueError('Unexpected workbook structure')
    passwords=[row[2] for row in rows]
    if (len(set(passwords))!=18 or any(not isinstance(value,str) or len(value)!=8 or
            (not ROTATED_PASSWORD.fullmatch(value) and (rotated or set(value)-set(PILOT_PASSWORD_ALPHABET)))
            for value in passwords)):
        raise ValueError('Workbook contains invalid passwords')
    return rows


def write_workbook(path,rows):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    workbook=Workbook()
    worksheet=workbook.active
    worksheet.title='Дані для входу'
    worksheet.append(HEADER)
    for row in rows:
        worksheet.append(row)
    for row in worksheet.iter_rows(min_row=2):
        for cell in row:
            cell.data_type='s'
    for cell in worksheet[1]:
        cell.font=Font(bold=True,color='FFFFFF')
        cell.fill=PatternFill('solid',fgColor='273144')
    for cell in worksheet['C'][1:]:
        cell.number_format='@'
        cell.font=Font(name='Consolas')
    password_width=max(16,max((len(row[2]) for row in rows),default=0)+4)
    for column,width in zip('ABC',(22,14,password_width)):
        worksheet.column_dimensions[column].width=width
    worksheet.freeze_panes='A2'
    with path.open('xb') as file:
        workbook.save(file)
        file.flush()
        os.fsync(file.fileno())


def roster(conn):
    rows=conn.execute(f'''SELECT p.alias,p.admission,p.local_password_only,a.id,a.login,a.password_hash,{ACTIVE_PRO_SQL} AS pro
        FROM study_pilot_participant p JOIN learner_account a ON a.id=p.account_id
        WHERE p.alias=ANY(%s) AND a.is_test AND a.role='learner' AND a.deleted_at IS NULL
        ORDER BY substring(p.alias FROM 5)::int FOR UPDATE OF a,p''',(list(ALIASES),)).fetchall()
    if (tuple(r['alias'] for r in rows)!=ALIASES or any(r['alias']!=r['login'] or not r['pro'] for r in rows)
            or [r['admission'] for r in rows]!=['active']*15+['reserve']*3):
        raise RuntimeError('The prepared pilot roster does not match the authorized cohort')
    return rows


def hashes_match(rows,people):
    return all(check_password(entry[2],person['password_hash']) for entry,person in zip(rows,people,strict=True))


def verify_hashes(rows,people):
    if not hashes_match(rows,people):
        raise RuntimeError('The private workbook does not match the current passwords')


def issue(destination,names):
    args,_=checked_backup(DATABASE)
    staging=destination.with_name('.'+FILENAME+'.pending')
    issued=0
    wrote_stage=False
    with psycopg.connect(**args,autocommit=True,row_factory=dict_row) as conn:
        try:
            with conn.transaction():
                conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ')
                conn.execute(f'SET LOCAL ROLE {OWNER}')
                conn.execute("SELECT pg_advisory_xact_lock(hashtext('study-pilot-provision'))")
                people=roster(conn)
                if destination.exists() or staging.exists():
                    rows=workbook_rows(destination if destination.exists() else staging)
                    if tuple(row[0] for row in rows)!=names:
                        raise ValueError('Names differ from the existing private workbook')
                    verify_hashes(rows,people)
                else:
                    columns,_=fingerprints(conn)
                    columns['learner_account'].remove('password_hash')
                    # Reissuing an existing password can revoke its live sessions.
                    if any(person['password_hash'] for person in people):
                        columns.pop('account_device_session')
                    _,before=fingerprints(conn,columns)
                    used=set()
                    rows=[(name,person['alias'],temporary_password(used)) for name,person in zip(names,people)]
                    wrote_stage=True
                    write_workbook(staging,rows)
                    if workbook_rows(staging)!=rows:
                        raise RuntimeError('Workbook verification failed')
                    for entry,person in zip(rows,people):
                        set_participant_password(conn,person['id'],entry[2],reissue=bool(person['password_hash']))
                    verify_hashes(rows,roster(conn))
                    _,after=fingerprints(conn,columns)
                    if before!=after:
                        raise RuntimeError('Protected database records changed')
                    issued=len(rows)
        except Exception:
            if wrote_stage:
                # On a connection failure at commit leave the private stage for a hash-checked retry.
                if not conn.broken:
                    staging.unlink(missing_ok=True)
            raise
    if not destination.exists():
        staging.rename(destination)
    print(f'{issued} passwords issued. 18 workbook rows verified against the installed hashes.')


def rotate(destination):
    args,_=checked_backup(DATABASE)
    staging=destination.with_name(ROTATION_STAGING)
    updated=0
    with psycopg.connect(**args,autocommit=True,row_factory=dict_row) as conn:
        # Keep the filesystem publication and database update under one provisioning lock.
        conn.execute("SELECT pg_advisory_lock(hashtext('study-pilot-provision'))")
        with conn.transaction():
            conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ')
            conn.execute(f'SET LOCAL ROLE {OWNER}')
            people=roster(conn)
            current=workbook_rows(destination)
            names=[row[:2] for row in current]
            # If the previous run committed but could not replace Excel, publish its verified stage.
            pending=workbook_rows(staging,rotated=True) if staging.exists() else None
            if pending and [row[:2] for row in pending]!=names:
                raise RuntimeError('Staged roster differs from the private workbook')
            if pending and all(person['local_password_only'] for person in people) and hashes_match(pending,people):
                rows=pending
            else:
                verify_hashes(current,people)
                if pending:
                    staging.unlink()
                if all(ROTATED_PASSWORD.fullmatch(row[2]) for row in current) and all(person['local_password_only'] for person in people):
                    rows=current
                else:
                    columns,_=fingerprints(conn)
                    for key in ('password_hash','login_failures','login_retry_at','login_relock'):
                        columns['learner_account'].remove(key)
                    columns['study_pilot_participant'].remove('local_password_only')
                    columns.pop('account_device_session')
                    _,before=fingerprints(conn,columns)
                    digits=secrets.SystemRandom().sample(range(100),len(people))
                    rows=[(*entry,f'retset{number:02d}') for entry,number in zip(names,digits,strict=True)]
                    write_workbook(staging,rows)
                    if workbook_rows(staging,rotated=True)!=rows:
                        raise RuntimeError('Staged workbook could not be verified')
                    for entry,person in zip(rows,people,strict=True):
                        owner=person['id']
                        set_participant_password(conn,owner,entry[2],reissue=True)
                        conn.execute(RESET_SQL,(owner,))
                        conn.execute('UPDATE study_pilot_participant SET local_password_only=true WHERE account_id=%s',(owner,))
                    people=roster(conn)
                    verify_hashes(rows,people)
                    _,after=fingerprints(conn,columns)
                    if before!=after or not all(person['local_password_only'] for person in people):
                        raise RuntimeError('Protected database records changed')
                    updated=len(rows)
        if staging.exists():
            try:
                os.replace(staging,destination)
            except PermissionError:
                raise SystemExit('Workbook replacement is blocked. The staged file matches PostgreSQL. '
                                 'Close Excel and rerun the same operation.') from None
        if workbook_rows(destination,rotated=True)!=rows:
            raise RuntimeError('Published workbook differs from the verified roster')
    print(f'{updated} passwords rotated. 18 private workbook rows verified against the installed hashes. Backup verified.')


def verify_login(destination,alias):
    password=next(row[2] for row in workbook_rows(destination) if row[1]==alias)
    # Request only the fixed local development service. Credentials never go into query strings.
    with httpx.Client(base_url='http://127.0.0.1:5173',trust_env=False,timeout=10) as client:
        csrf=client.get('/api/session').raise_for_status().json()['csrf_token']
        response=client.post('/api/account/login',headers={'X-CSRF-Token':csrf},
                             json={'login':alias,'password':password,'device_name':'Pilot access verification'})
        if response.status_code!=200 or not response.json().get('signed_in'):
            raise RuntimeError(f'Live login verification failed, HTTP {response.status_code}')
        token=client.cookies.get(DEVICE_COOKIE)
        try:
            account=client.get('/api/account').raise_for_status().json()
            if account['pilot_alias']!=alias or not account['school_access']:
                raise RuntimeError('Live login did not resolve the verified pilot account and PRO grant')
        finally:
            # Release only the trusted-device slot created by this one clean verification client.
            with ProjectPostgres().connect() as conn,conn.transaction():
                device=conn.execute('''SELECT d.id,d.account_id FROM account_device d
                    JOIN study_pilot_participant p ON p.account_id=d.account_id
                    WHERE p.alias=%s AND d.device_sha256=%s''',(alias,digest(token))).fetchone()
                if not device:
                    raise RuntimeError('Verification device not found')
                lock_accounts(conn,device['account_id'])
                revoke_device(conn,device['account_id'],device['id'])
    print(f'Live HTTP login and PRO verified for {alias}. Verification device released.')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory',type=Path,required=True)
    operation=parser.add_mutually_exclusive_group()
    operation.add_argument('--verify-login',choices=ALIASES[:15])
    operation.add_argument('--rotate-local-passwords',action='store_true')
    args=parser.parse_args()
    directory=args.directory.resolve(strict=True)
    if not directory.is_dir() or directory.is_relative_to(ROOT):
        raise SystemExit('The workbook requires a private directory outside the project')
    target=directory/FILENAME
    if args.verify_login:
        verify_login(target,args.verify_login)
    elif args.rotate_local_passwords:
        rotate(target)
    else:
        names=tuple(line.strip() for line in sys.stdin if line.strip())
        if len(names)!=len(ALIASES):
            raise SystemExit('Provide 18 participant names, in alias order, through stdin')
        issue(target,names)
