"""Export an explicit allowlist of application content, never learner data.

This is a versioned content bundle, not a PostgreSQL backup. The database is
accessed in a read-only repeatable-read transaction. Media stay at their exact
runtime paths; the manifest lists the files that must accompany the content.
Private ASR audio/transcripts, credentials, attempts and progress are excluded.
"""
import hashlib
import json
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path

from psycopg import sql
from local_postgres import ProjectPostgres

ROOT = Path(__file__).resolve().parents[2]
OUTPUT = ROOT / 'database/content/current'
TABLES = (
    'bank_release', 'source_document', 'vehicle_category', 'topic',
    'topic_category_scope', 'study_subtopic', 'question', 'answer_option',
    'bank_record_review', 'external_practice_admission', 'media_asset',
    'question_media', 'question_category', 'question_study_topic',
    'pdr_reference', 'question_pdr', 'question_rule_review',
    'question_explanation', 'regulation_revision', 'regulation_section',
    'regulation_group', 'regulation_block', 'regulation_question',
    'regulation_illustration', 'explanation_artwork_permission',
    'explanation_illustration', 'video_lecture', 'lecture_regulation',
    'lecture_chapter', 'video_segment', 'question_video',
    'regulation_video_segment', 'topic_video', 'hardest_question_seed',
    'hardest_question_source', 'hardest_editorial_member',
    'hardest_editorial_import', 'hardest_collection_state',
    'hardest_collection_event',
)
FORBIDDEN_COLUMNS = {'profile_id', 'learner_id', 'session_id', 'token_sha256',
                     'password', 'csrf_token', 'selected_ordinal', 'elapsed_ms'}


def encode(value):
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    raise TypeError(type(value).__name__)


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, default=encode) + '\n', encoding='utf8')


def main():
    OUTPUT.mkdir(parents=True, exist_ok=True)
    manifest = {'format': 'pdr-application-content-v1', 'exported_at': datetime.now(timezone.utc).isoformat(),
                'contains_personal_data': False, 'contains_user_statistics': False,
                'excluded': ['learner profiles, attempts, exams, history, progress, bookmarks, preferences',
                             'dynamic answer statistics, credentials, local database storage and backups',
                             'original videos, audio, ASR models and full transcripts'],
                'tables': [], 'assets': []}
    media = {}
    with ProjectPostgres().connect() as conn, conn.transaction():
        conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        manifest['practice_questions'] = conn.execute('SELECT count(*) AS n FROM practice_question').fetchone()['n']
        for table in TABLES:
            columns = conn.execute("SELECT column_name FROM information_schema.columns WHERE table_schema='public' AND table_name=%s ORDER BY ordinal_position", (table,)).fetchall()
            assert columns and not FORBIDDEN_COLUMNS.intersection(r['column_name'] for r in columns), table
            rows = conn.execute(sql.SQL('SELECT * FROM {}').format(sql.Identifier(table))).fetchall()
            rows.sort(key=lambda row: json.dumps(row, ensure_ascii=False, sort_keys=True, default=encode))
            target = OUTPUT / (table + '.json')
            write(target, rows)
            manifest['tables'].append({'name': table, 'file': target.name, 'rows': len(rows), 'sha256': hashlib.sha256(target.read_bytes()).hexdigest()})
            if table in ('media_asset', 'regulation_illustration'):
                for row in rows:
                    if not row.get('local_path'):
                        continue
                    path = (ROOT / row['local_path']).resolve()
                    assert path.is_relative_to(ROOT / 'database/generated') and path.suffix.lower() in ('.png', '.jpg', '.jpeg', '.webp', '.svg'), path
                    data = path.read_bytes()
                    digest = hashlib.sha256(data).hexdigest()
                    assert digest == row['sha256'], path
                    relative = path.relative_to(ROOT).as_posix()
                    media[relative] = {'path': relative, 'sha256': digest, 'bytes': len(data)}
    manifest['assets'] = [media[key] for key in sorted(media)]
    write(OUTPUT / 'manifest.json', manifest)
    print(json.dumps({'content_tables': len(TABLES), 'practice_questions': manifest['practice_questions'],
                      'assets': len(media), 'asset_bytes': sum(x['bytes'] for x in media.values()),
                      'personal_data_exported': False, 'database_writes': 0}))


if __name__ == '__main__':
    main()
