"""Full local project backup and restore into a NEW, isolated database.

Never drops a database or replaces live data. Secrets stay in existing private
passfiles. The restored database is left read-only and inaccessible to PUBLIC.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import uuid
from datetime import datetime, timezone
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.rows import dict_row

from local_postgres import ADMIN, DATABASE, ROOT, ProjectPostgres, clean_environment


def private_output(value):
    path = Path(value).resolve()
    if not path.is_relative_to((ROOT / 'database/generated').resolve()):
        raise ValueError('Backup must remain under ignored database/generated/')
    for args in (['check-ignore', '--quiet', str(path / 'database.dump')],):
        if subprocess.run(['git', *args], cwd=ROOT, capture_output=True).returncode:
            raise ValueError('Backup directory is not ignored')
    tracked = subprocess.run(['git', 'ls-files', '--', str(path)], cwd=ROOT,
                             capture_output=True, check=True)
    if tracked.stdout.strip():
        raise ValueError('Backup directory contains tracked files')
    return path


def write_json(path, value):
    with path.open('x', encoding='utf8') as out:
        json.dump(value, out, ensure_ascii=False, indent=2, default=str)


def restore_name(value):
    if not re.fullmatch(r'degree_pdr_restore_\d{8}_\d{6}_[0-9a-f]{8}', value):
        raise ValueError('Expected a uniquely named isolated restore database')
    if value == DATABASE:
        raise ValueError('Live database is never a restore target')
    return value


def table_manifest(c):
    """MVCC table contents, per-row SHA256 sorted to avoid order dependence."""
    c.execute("SET LOCAL TimeZone='UTC'")
    c.execute("SET LOCAL DateStyle='ISO'")
    c.execute('SET LOCAL extra_float_digits=3')
    names = c.execute("""SELECT n.nspname AS schema, t.relname AS name
        FROM pg_class t JOIN pg_namespace n ON n.oid=t.relnamespace
        WHERE t.relkind='r' AND n.nspname NOT IN ('pg_catalog','information_schema')
          AND n.nspname NOT LIKE 'pg_toast%' AND n.nspname NOT LIKE 'pg_temp%'
        ORDER BY n.nspname,t.relname""").fetchall()
    result = {}
    for table in names:
        hashes = []
        query = sql.SQL('SELECT row_to_json(t)::text AS row FROM {}.{} t').format(
            sql.Identifier(table['schema']), sql.Identifier(table['name']))
        with c.cursor(name='backup_hash_' + uuid.uuid4().hex) as cursor:
            cursor.execute(query)
            for row in cursor:
                hashes.append(hashlib.sha256(row['row'].encode('utf8')).digest())
        result[table['schema'] + '.' + table['name']] = {
            'rows': len(hashes), 'sha256': hashlib.sha256(b''.join(sorted(hashes))).hexdigest()}
    return result


def structural_manifest(c):
    return {
        # pg_dump discards storage slots of previously dropped columns. Compare
        # the order visible to SQL callers, not the old physical attribute numbers.
        'columns': c.execute("""SELECT table_schema,table_name,column_name,
            row_number() OVER (PARTITION BY table_schema,table_name ORDER BY ordinal_position) AS ordinal_position,
            data_type,udt_name,is_nullable,column_default,is_identity,identity_generation
            FROM information_schema.columns WHERE table_schema='public'
            ORDER BY table_name,ordinal_position""").fetchall(),
        'constraints': c.execute("""SELECT t.relname AS table_name,k.conname,k.contype,
            k.convalidated,pg_get_constraintdef(k.oid) AS definition
            FROM pg_constraint k JOIN pg_class t ON t.oid=k.conrelid
            JOIN pg_namespace n ON n.oid=t.relnamespace WHERE n.nspname='public'
            ORDER BY t.relname,k.conname""").fetchall(),
        'indexes': c.execute("""SELECT tablename,indexname,indexdef FROM pg_indexes
            WHERE schemaname='public' ORDER BY tablename,indexname""").fetchall(),
        'views': c.execute("""SELECT c.relname AS table_name,pg_get_viewdef(c.oid,true) AS view_definition
            FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
            WHERE n.nspname='public' AND c.relkind='v' ORDER BY c.relname""").fetchall(),
        'functions': c.execute("""SELECT p.proname,pg_get_function_identity_arguments(p.oid) AS args,
            pg_get_functiondef(p.oid) AS definition FROM pg_proc p
            JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='public'
            AND p.prokind IN ('f','p') ORDER BY p.proname,args""").fetchall(),
        'triggers': c.execute("""SELECT t.tgname,c.relname,pg_get_triggerdef(t.oid) AS definition
            FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid
            JOIN pg_namespace n ON n.oid=c.relnamespace
            WHERE n.nspname='public' AND NOT t.tgisinternal ORDER BY c.relname,t.tgname""").fetchall(),
    }


def run_backup(output):
    target = private_output(output)
    target.mkdir(parents=True, exist_ok=False)
    if os.name == 'nt':
        identity_csv = subprocess.check_output(['whoami.exe', '/user', '/fo', 'csv', '/nh'], text=True)
        sid = re.search(r'S-1-\d+(?:-\d+)+', identity_csv).group()
        acl = subprocess.run(['icacls.exe', str(target), '/inheritance:r', '/grant:r',
                              f'*{sid}:(OI)(CI)F', '*S-1-5-18:(OI)(CI)F'], capture_output=True)
        if acl.returncode:
            raise RuntimeError('Cannot restrict access to the new private backup directory')
    else:
        target.chmod(0o700)
    project = ProjectPostgres()
    identity = project.identity()
    binary = Path(project.settings()['bin'])
    env = clean_environment()
    env['PGPASSFILE'] = str(project.root / 'owner.pgpass')
    archive = target / 'database.dump'
    created = datetime.now(timezone.utc)
    with project.connect() as c, c.transaction():
        c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        c.execute("SET LOCAL statement_timeout='120s'")
        snapshot = c.execute('SELECT pg_export_snapshot() AS id').fetchone()['id']
        source = {'tables': table_manifest(c), 'structure': structural_manifest(c)}
        command = [str(binary / 'pg_dump.exe'), '-h', '127.0.0.1', '-p', '55432',
                   '-U', project.connection_args()['user'], '-d', DATABASE, '--no-password',
                   '--format=custom', '--file', str(archive), '--snapshot', snapshot,
                   '--lock-wait-timeout=15000']
        with (target / 'dump.log').open('x', encoding='utf8') as log:
            completed = subprocess.run(command, env=env, stdout=log, stderr=log, timeout=600,
                                       creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        if completed.returncode or not archive.is_file() or archive.stat().st_size == 0:
            raise RuntimeError('Backup failed; inspect private dump.log')
    write_json(target / 'source-manifest.json', source)
    name = restore_name('degree_pdr_restore_' + created.strftime('%Y%m%d_%H%M%S_') + uuid.uuid4().hex[:8])
    with psycopg.connect(**project.connection_args(admin=True), autocommit=True, row_factory=dict_row) as admin:
        if admin.execute('SELECT 1 FROM pg_database WHERE datname=%s', (name,)).fetchone():
            raise ValueError('Restore target already exists')
        admin.execute(sql.SQL('CREATE DATABASE {} OWNER {} TEMPLATE template0').format(
            sql.Identifier(name), sql.Identifier(ADMIN)))
        admin.execute(sql.SQL('REVOKE CONNECT ON DATABASE {} FROM PUBLIC').format(sql.Identifier(name)))
    write_json(target / 'restore-target.json', {'database': name, 'host': '127.0.0.1', 'port': 55432,
                                              'live_database': DATABASE, 'created_new': True})
    env['PGPASSFILE'] = str(project.root / 'admin.pgpass')
    command = [str(binary / 'pg_restore.exe'), '-h', '127.0.0.1', '-p', '55432', '-U', ADMIN,
               '-d', name, '--no-password', '--no-owner', '--no-privileges',
               '--exit-on-error', '--single-transaction', str(archive)]
    with (target / 'restore.log').open('x', encoding='utf8') as log:
        restored = subprocess.run(command, env=env, stdout=log, stderr=log, timeout=600,
                                  creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if restored.returncode:
        raise RuntimeError('Isolated restore failed; live database untouched; inspect restore.log')
    args = {**project.connection_args(admin=True), 'dbname': name}
    with psycopg.connect(**args, autocommit=True, row_factory=dict_row) as c, c.transaction():
        c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        actual = {'tables': table_manifest(c), 'structure': structural_manifest(c)}
    write_json(target / 'restored-manifest.json', actual)
    with psycopg.connect(**project.connection_args(admin=True), autocommit=True) as admin:
        admin.execute(sql.SQL('ALTER DATABASE {} SET default_transaction_read_only=on').format(sql.Identifier(name)))
    mismatch = [k for k in source if source[k] != actual[k]]
    report = {'passed': not mismatch, 'created_at': created.isoformat(), 'database': DATABASE,
              'server_system_identifier': identity['system_identifier'], 'restore_database': name,
              'restore_is_new_and_read_only': True, 'public_connect_revoked': True,
              'dump_bytes': archive.stat().st_size, 'dump_sha256': hashlib.sha256(archive.read_bytes()).hexdigest(),
              'tables_verified': len(source['tables']), 'rows_verified': sum(t['rows'] for t in source['tables'].values()),
              'content_and_schema_mismatches': mismatch, 'dump_exit_code': completed.returncode,
              'restore_exit_code': restored.returncode, 'live_database_replaced': False,
              'scope': 'Full database logical backup including schema/data/sequences; roles/passwords and external media files are not inside pg_dump.'}
    write_json(target / 'verification.json', report)
    if mismatch:
        raise ValueError('Restored data/schema mismatch; inspect private manifests')
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True)
    print(json.dumps(run_backup(parser.parse_args().output), ensure_ascii=False))
