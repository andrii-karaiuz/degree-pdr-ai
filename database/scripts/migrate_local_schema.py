"""Apply the checksum-checked migration chain only to this project's local DB."""
import json
from category_postgres_importer import apply_migrations
from local_postgres import ProjectPostgres


def main():
    with ProjectPostgres().connect() as conn:
        # ProjectPostgres verifies the private cluster, port, database and owner.
        conn.execute('SET default_transaction_read_only=off')
        before={r['name'] for r in conn.execute('SELECT name FROM bank_schema_migration')}
        apply_migrations(conn)
        after={r['name'] for r in conn.execute('SELECT name FROM bank_schema_migration')}
        print(json.dumps({'database':'degree_pdr_ai','applied':sorted(after-before),'migration_count':len(after)}))


if __name__=='__main__':main()
