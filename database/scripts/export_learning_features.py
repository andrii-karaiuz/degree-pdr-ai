"""Export prospective learning features to stdout from the configured authorized database."""
import json
from pathlib import Path
import sys

import psycopg
from psycopg.rows import dict_row

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from backend.app.config import Settings
from backend.app.learning_features import export_examples


def main():
    settings=Settings()
    with psycopg.connect(**settings.connection_kwargs(),row_factory=dict_row,autocommit=True) as conn,conn.transaction():
        conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        for row in export_examples(conn,settings):
            print(json.dumps(row,ensure_ascii=False,separators=(',',':')))


if __name__=='__main__':
    main()
