"""Compatibility entry point for the current, category-scoped normal-search QA.

The public key-review endpoint has been removed. Fingerprint helper is shared
with the offline audit; all browser writers use the disposable test database.
"""
import sys
from pathlib import Path
from psycopg import sql
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'database/scripts'))


def snapshot(connection,tables):
    with connection.transaction():
        connection.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        return {table:connection.execute(sql.SQL("SELECT count(*) AS n,md5(coalesce(string_agg(to_jsonb(t)::text,'|' ORDER BY to_jsonb(t)::text),'')) AS sha FROM {} t").format(sql.Identifier(table))).fetchone()
                for table in sorted(tables)}



def run():
    from frontend.e2e.normal_search_check import run as current_check
    current_check()


if __name__=='__main__':run()
