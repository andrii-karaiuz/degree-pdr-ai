"""Disposable local PostgreSQL clone for fixed web-pilot verification."""
from pathlib import Path
import sys
from uuid import uuid4

import psycopg
from psycopg import sql
from psycopg.rows import dict_row

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from author_notes_isolated import DATABASE as TEMPLATE
from local_postgres import ProjectPostgres,OWNER,DATABASE as LIVE
from category_postgres_importer import apply_migrations
from backend.app.config import Settings


class FixedPilotDatabase:
    def __init__(self):
        self.name='degree_pdr_fixed45_test_'+uuid4().hex[:12]
        self.admin=ProjectPostgres().connection_args(admin=True)
        assert self.name!=LIVE and TEMPLATE!=LIVE

    def __enter__(self):
        with psycopg.connect(**self.admin,autocommit=True) as conn:
            conn.execute(sql.SQL('CREATE DATABASE {} OWNER {} TEMPLATE {}').format(
                sql.Identifier(self.name),sql.Identifier(OWNER),sql.Identifier(TEMPLATE)))
        with self.connect(write=True) as conn:apply_migrations(conn)
        return self

    def kwargs(self,write=False):
        return {**self.admin,'dbname':self.name,'application_name':'fixed45-isolated-verification',
                'options':f'-c role={OWNER} -c default_transaction_read_only={"off" if write else "on"} -c search_path=public,pg_catalog'}

    def connect(self,write=False):
        conn=psycopg.connect(**self.kwargs(write),autocommit=True,row_factory=dict_row)
        assert conn.info.dbname==self.name and conn.info.dbname!=LIVE
        return conn

    def settings(self,**options):
        database=self
        class IsolatedSettings(Settings):
            def connection_kwargs(self,write=False):return database.kwargs(write)
        return IsolatedSettings(_env_file=None,analytics_origin='test',accounts_enabled=False,public_mode=False,
            admin_alert_email='',allowed_origins=['http://127.0.0.1:5191'],**options)

    def __exit__(self,*_):
        assert self.name.startswith('degree_pdr_fixed45_test_') and self.name not in (LIVE,TEMPLATE)
        with psycopg.connect(**self.admin,autocommit=True) as conn:
            conn.execute(sql.SQL('DROP DATABASE {} WITH (FORCE)').format(sql.Identifier(self.name)))
