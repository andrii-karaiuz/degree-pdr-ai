"""Apply the account schema or manage administrator roles from a trusted shell."""
import argparse
import hashlib
from datetime import datetime, timezone
from pathlib import Path
import subprocess
import sys
from uuid import UUID

import psycopg
from psycopg.rows import dict_row

from local_postgres import ROOT, ProjectPostgres, clean_environment
from category_postgres_importer import apply_migrations

sys.path.insert(0, str(ROOT))
from backend.app.config import Settings
from backend.app.accounts import expire_account_sessions


ACCOUNT_MIGRATIONS = {
    '038_accounts.sql', '039_account_identity_and_access.sql', '040_account_device_notifications.sql',
    '041_school_students.sql',
    '042_student_lifecycle.sql',
    '043_encrypted_school_codes.sql',
    '044_account_cabinet.sql',
    '045_liqpay_orders.sql',
    '046_registration_and_leaderboard.sql', '047_users_rating_moderation.sql',
    '048_complete_topic_rating.sql', '049_public_rating_projection.sql', '050_user_numbers.sql',
    '051_forum.sql', '052_forum_booking_link.sql', '053_forum_booking_link_text.sql',
    '054_account_device_sessions.sql', '055_account_session_revocation.sql', '056_account_notifications.sql',
    '057_learning_streak.sql', '058_streak_video_start.sql',
    '059_name_field_moderation.sql',
    '060_personal_review.sql', '061_review_theory_history.sql', '062_nickname_policy.sql',
    '063_review_topics_7_8.sql', '064_resume_personal_review.sql', '065_review_lessons.sql',
    '066_problem_reports_analytics.sql', '067_registration_terms.sql', '068_adaptive_review.sql',
    '069_learning_interactions.sql', '070_learning_interaction_images.sql', '071_verified_bank_text.sql',
    '072_personal_review_history.sql', '073_review_mapping_coverage.sql',
}


def migrate_local(db):
    with db.connect() as conn:
        applied = {row['name'] for row in conn.execute('SELECT name FROM bank_schema_migration')}
        pending = {p.name for p in (ROOT/'database/migrations').glob('*.sql')} - applied
        if pending - ACCOUNT_MIGRATIONS:
            raise ValueError('Other migrations are pending. Migrate the base schema first.')
        if not pending:
            apply_migrations(conn)
            print('Account migrations already applied.')
            return

        binary = Path(db.settings()['bin'])
        connection = db.connection_args()
        folder = db.root / 'account-backups' / datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
        folder.mkdir(parents=True, exist_ok=False)
        archive = folder / 'degree-pdr-ai.dump'
        environment = clean_environment()
        environment['PGPASSFILE'] = str(db.root/'owner.pgpass')
        subprocess.run([str(binary/'pg_dump.exe'), '--format=custom', '--no-password',
                        f'--host={connection["host"]}', f'--port={connection["port"]}',
                        f'--username={connection["user"]}', f'--dbname={connection["dbname"]}',
                        f'--file={archive}'], env=environment, check=True, timeout=150)
        listing = subprocess.run([str(binary/'pg_restore.exe'), '--list', str(archive)],
                                 env=environment, capture_output=True, check=True, timeout=30).stdout
        if not listing:
            raise ValueError('Backup archive has no contents')
        (folder/'archive-list.txt').write_bytes(listing)
        with archive.open('rb') as stream:
            checksum = hashlib.file_digest(stream, 'sha256').hexdigest()
        (folder/'archive.sha256').write_text(checksum+'  '+archive.name+'\n', encoding='ascii')
        apply_migrations(conn)
        print('Applied:', ', '.join(sorted(pending)))
        print('Backup:', archive)
        print('SHA-256:', checksum)


def update_role(conn, identity, role):
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(hashtextextended('account-admin-membership',0))")
        row = conn.execute('''SELECT a.role,EXISTS(SELECT 1 FROM account_identity i
            WHERE i.account_id=a.id) AS verified FROM learner_account a
            WHERE a.id=%s FOR UPDATE''',(identity,)).fetchone()
        if row is None:
            raise ValueError('Account ID not found.')
        if role=='admin' and not row['verified']:
            raise ValueError('The account must first verify an identity.')
        if row['role']==role:
            return False
        conn.execute('UPDATE learner_account SET role=%s WHERE id=%s',(role,identity))
        expire_account_sessions(conn,identity)
        conn.execute('INSERT INTO account_audit(action,target_id) VALUES(%s,%s)',
                     ('admin_role_granted' if role=='admin' else 'admin_role_revoked',identity))
        return True


def update_test_status(conn, identity, is_test):
    with conn.transaction():
        row=conn.execute('SELECT is_test FROM learner_account WHERE id=%s FOR UPDATE',(identity,)).fetchone()
        if row is None:
            raise ValueError('Account ID not found.')
        if row['is_test']==is_test:
            return False
        conn.execute('UPDATE learner_account SET is_test=%s WHERE id=%s',(is_test,identity))
        conn.execute('INSERT INTO account_audit(action,target_id) VALUES(%s,%s)',
                     ('test_account_marked' if is_test else 'test_account_unmarked',identity))
        return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    operations = parser.add_subparsers(dest='action',required=True)
    operations.add_parser('migrate', help='Back up and migrate the verified local database')
    for action in ('grant','revoke','mark-test','unmark-test'):
        operation=operations.add_parser(action)
        operation.add_argument('account_id', type=UUID)
        operation.add_argument('--database',help='Exact database name from the deployed environment. Omit for the verified local database.')
    args = parser.parse_args()
    if args.action=='migrate':
        migrate_local(ProjectPostgres())
        return
    if args.database:
        connection = Settings().connection_kwargs(write=True)
        if connection.get('dbname')!=args.database:
            parser.error('Explicit database name differs from configuration.')
        host=connection.get('host','')
        if host and not host.startswith('/') and host not in ('127.0.0.1','localhost','::1'):
            connection['sslmode']='verify-full'
        conn = psycopg.connect(**connection,autocommit=True,row_factory=dict_row)
    else:
        conn = ProjectPostgres().connect()
    with conn:
        if args.database and conn.info.dbname!=args.database:
            parser.error('Connected to an unexpected database.')
        if args.action in ('mark-test','unmark-test'):
            changed=update_test_status(conn,args.account_id,args.action=='mark-test')
            print('Test account status '+('updated.' if changed else 'already set.'))
            return
        role = 'admin' if args.action=='grant' else 'learner'
        changed = update_role(conn,args.account_id,role)
    print(f'Role {role} for {args.account_id}. '+('Sign in again to use the new role.' if changed else 'Already set.'))


if __name__=='__main__':
    main()
