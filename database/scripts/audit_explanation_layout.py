"""Read every effective public explanation without sessions, writes or key changes."""
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT));sys.path.insert(0, str(ROOT / 'database/scripts'))
from local_postgres import ProjectPostgres
from author_note_publication import published_view, write
from psycopg import sql

OUT = ROOT / 'database/generated/explanation-layout/20261121'
PROTECTED = ['question', 'answer_option', 'bank_record_review', 'question_explanation',
             'question_rule_review', 'regulation_question', 'regulation_block', 'explanation_illustration']


def fingerprints(c):
    return {table: c.execute(sql.SQL("SELECT count(*) AS count,md5(coalesce(string_agg(to_jsonb(t)::text,'|' ORDER BY to_jsonb(t)::text),'')) AS digest FROM {} t").format(sql.Identifier(table))).fetchone() for table in PROTECTED}


def main():
    records = []
    with ProjectPostgres().connect() as c, c.transaction():
        c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        before = fingerprints(c)
        questions = c.execute('SELECT id,source_key FROM practice_question ORDER BY id').fetchall()
        assert len(questions) == 2332
        for index, q in enumerate(questions, 1):
            payload = published_view(c, q['id'])
            records.append({**q, 'payload': payload})
            if index % 500 == 0:print('Read-only explanations:', index, flush=True)
        assert before == fingerprints(c)
    write(OUT / 'source-fingerprints.json', before)
    write(OUT / 'runtime-explanations.json', records)
    summary = {'read_only': True, 'questions': len(records),
               'statuses': dict(Counter(r['payload']['status'] for r in records)),
               'notes': sum(bool(r['payload'].get('author_note')) for r in records),
               'multi_quote_questions': sum(len(r['payload']['rules']) > 1 for r in records)}
    write(OUT / 'inventory.json', summary)
    print(json.dumps(summary))


if __name__ == '__main__':main()
