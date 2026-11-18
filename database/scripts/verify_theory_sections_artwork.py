"""Read-only final audit: originals, exact bindings, deduplication, protected data."""
from collections import Counter, defaultdict
import argparse
from datetime import datetime, timezone
import hashlib
import io
import json
from pathlib import Path
import sys

from PIL import Image
from psycopg import sql
from local_postgres import ProjectPostgres
from manage_theory_artwork import BASE, RUN, ROOT, DOC, check, decode_original
from fetch_section1_artwork import write_json
from deduplicate_theory_artwork import pixel_key
sys.path.insert(0, str(ROOT))
from backend.app.theory_illustrations import TheoryImageStore
from backend.tests.test_database_api import snapshot


def fingerprint(rows):
    data=sorted(json.dumps(r,sort_keys=True,ensure_ascii=False,default=str) for r in rows)
    return [len(rows),hashlib.sha256('\n'.join(data).encode()).hexdigest()]


def same_artwork(original,served):
    if original==served:return True
    return pixel_key(original)==pixel_key(served)


def main(first=2,last=11,audit_concurrent_reading=False):
    run=BASE/('sections-34' if first==34 else 'sections-12-33' if first>=12 else 'sections-2-11')
    label=str(first) if first==last else f'{first}–{last}'
    slug='sections-34' if first==last==34 else f'sections-{first}-{last}'
    sections=[];files=defaultdict(set);originals={};all_rows=[];all_local_files=defaultdict(set)
    for section in range(1,last+1):
        folder=BASE/f'section-{section}'
        catalog=json.loads((folder/'catalog.json').read_text(encoding='utf8'))
        # Audit even retained conflict files, without approving or displaying them.
        if section>1:
            for row in catalog['items']:
                assert row.get('decoded'),('Missing downloaded source',row['code'])
                for key,hash_key in [('original_path','original_sha256'),('local_path','sha256')]:
                    path=ROOT/row[key];raw=path.read_bytes();sha=hashlib.sha256(raw).hexdigest()
                    assert sha==row[hash_key],('File changed',path)
                    all_local_files[sha].add(row[key])
                _,rendered,_,size=decode_original(ROOT/row['original_path'])
                assert same_artwork(rendered,(ROOT/row['local_path']).read_bytes()) and size==(row['width'],row['height'])
        rows=[r for r in catalog['items'] if r['status']=='approved' and not r.get('duplicate_of')]
        if section>1:check(section)
        identities=set()
        for row in rows:
            identity=(row['locator'],row['sha256'])
            assert identity not in identities,('Repeated figure in same block',section,identity)
            identities.add(identity)
            raw,kind=TheoryImageStore().read(row)
            files[row['sha256']].add(row['local_path'])
            if row.get('original_path'):
                original=(ROOT/row['original_path']).read_bytes()
                assert hashlib.sha256(original).hexdigest()==row['original_sha256']
                originals[row['original_sha256']]=row['original_path']
                if section>1:
                    _,rendered,suffix,size=decode_original(ROOT/row['original_path'])
                    assert same_artwork(rendered,raw) and size==(row['width'],row['height']),('Original changed',row['code'])
            if kind!='image/svg+xml':
                with Image.open(io.BytesIO(raw)) as im:
                    im.load();assert im.size==(row['width'],row['height'])
            all_rows.append((section,row))
        if section>1:
            summary=json.loads((folder/'summary.json').read_text(encoding='utf8'))
            assert len(rows)==summary['integrated']
            if section>=first:sections.append(summary)
    # Repeated signs across sections/paragraphs must reference the same file.
    duplicate_paths={sha:sorted(paths) for sha,paths in files.items() if len(paths)>1}
    assert not duplicate_paths,duplicate_paths
    pixel_paths=defaultdict(set)
    for _,row in all_rows:
        if not row['local_path'].endswith('.svg'):
            pixel_paths[pixel_key((ROOT/row['local_path']).read_bytes())].add(row['local_path'])
    assert not {k:sorted(v) for k,v in pixel_paths.items() if len(v)>1},'Repeated decoded artwork'
    assert not {sha:paths for sha,paths in all_local_files.items() if len(paths)>1},'Repeated original or served files'
    baseline_path=run/'database-before.json'
    baseline=json.loads(baseline_path.read_text(encoding='utf8'))
    cutoff=datetime.fromtimestamp(baseline_path.stat().st_mtime,timezone.utc)
    mutable={'anonymous_profile','learning_run','learning_run_question','learning_attempt','learning_bookmark','exam_attempt',
             'regulation_bookmark','regulation_progress','regulation_preference','user_preference','progress_clear_challenge','cleared_run_request'}
    expected={'bank_schema_migration','regulation_illustration'}
    with ProjectPostgres().connect() as conn:
        current=snapshot(conn)
        protected={k:v for k,v in current.items() if k not in mutable|expected}
        changed=[k for k,v in protected.items() if list(v)!=baseline.get(k)]
        assert not changed,('Protected tables changed',changed)
        preserved={};concurrent_reading=None;concurrent_additions=[]
        for table in mutable:
            columns={r['column_name'] for r in conn.execute("SELECT column_name FROM information_schema.columns WHERE table_schema='public' AND table_name=%s",(table,))}
            if table=='anonymous_profile':
                rows=conn.execute('SELECT * FROM anonymous_profile WHERE created_at<%s',(cutoff,)).fetchall()
            elif 'profile_id' in columns:
                rows=conn.execute(sql.SQL('SELECT r.* FROM {} r JOIN anonymous_profile p ON p.id=r.profile_id WHERE p.created_at<%s').format(sql.Identifier(table)),(cutoff,)).fetchall()
            elif table=='learning_run_question':
                rows=conn.execute('SELECT q.* FROM learning_run_question q JOIN learning_run r ON r.id=q.run_id JOIN anonymous_profile p ON p.id=r.profile_id WHERE p.created_at<%s',(cutoff,)).fetchall()
            else:
                raise AssertionError(('Missing existing-history audit',table,columns))
            after=fingerprint(rows)
            if baseline[table]!=after and table=='regulation_progress' and audit_concurrent_reading:
                # Keep the default strict. An explicitly requested audit can
                # document concurrent live-reader updates;
                # it never restores a stale position or calls the rows equal.
                first_write=conn.execute("SELECT min(applied_at) AS at FROM bank_schema_migration WHERE applied_at>%s",(cutoff,)).fetchone()['at']
                updated=[row for row in rows if row['updated_at']>=cutoff]
                assert first==last==34 and first_write and len(updated)==1 and len(rows)==baseline[table][0]
                evidence_path=run/'concurrent-reading.json'
                previous=json.loads(evidence_path.read_text(encoding='utf8')) if evidence_path.exists() else None
                if updated[0]['updated_at']>=first_write:
                    assert previous,'Concurrent reading needs a recorded pre-migration observation'
                    initial=previous.get('initial_observation') or previous['candidate_updated_rows'][0]
                    assert str(updated[0]['profile_id'])==initial['profile_id']
                    assert datetime.fromisoformat(initial['updated_at'])<first_write
                else:initial=json.loads(json.dumps(dict(updated[0]),default=str))
                concurrent_reading={'table':table,'before_fingerprint':baseline[table],'after_fingerprint':after,
                    'candidate_updated_rows':[dict(row) for row in updated],
                    'initial_observation':initial,
                    'first_task_migration_at':first_write,'baseline_cutoff':cutoff,
                    'interpretation':'One preexisting profile continued reading, first observed before migration. Current position preserved. Full table row equality is unverified and not claimed.',
                    'full_table_equality_verified':False,
                    'audit_wrote_user_data':False}
                write_json(run/'concurrent-reading.json',json.loads(json.dumps(concurrent_reading,default=str)))
            elif baseline[table]!=after and audit_concurrent_reading and table in {'learning_run','learning_run_question','learning_attempt','exam_attempt'}:
                # Verify original rows exactly after excluding ONLY rows
                # demonstrably appended after the baseline, without deletion.
                if table=='learning_run':prior=[row for row in rows if row['started_at']<cutoff]
                elif table=='learning_attempt':prior=[row for row in rows if row['answered_at']<cutoff]
                else:
                    prior_runs={row['id'] for row in conn.execute('SELECT id FROM learning_run WHERE started_at<%s',(cutoff,))}
                    prior=[row for row in rows if row['run_id'] in prior_runs]
                assert fingerprint(prior)==baseline[table],('Existing history rows changed, not just concurrent additions',table)
                concurrent_additions.append({'table':table,'new_rows':len(rows)-len(prior),
                    'original_rows_match_baseline':True,'audit_wrote_user_data':False})
            else:
                assert baseline[table]==after,('Existing user history changed',table,baseline[table],after)
            preserved[table]={'before':baseline[table],'existing_after':after}
        section1_rows=conn.execute('SELECT count(*) AS n FROM regulation_illustration i JOIN regulation_block b ON b.id=i.block_id JOIN regulation_section s ON s.id=b.section_id WHERE s.number=1').fetchone()['n']
        assert section1_rows==178
        old_ledger=run/'illustrations-before.json'
        old_ledger_count=None
        if old_ledger.exists():
            before=json.loads(old_ledger.read_text(encoding='utf8'))
            after=conn.execute('SELECT * FROM regulation_illustration WHERE id=ANY(%s) ORDER BY id',([r['id'] for r in before],)).fetchall()
            assert fingerprint(before)==fingerprint(after),'Existing illustration registry changed'
            old_ledger_count=len(before)
    report={'passed':True,'sections':sections,f'integrated_{first}_{last}':sum(s['integrated'] for s in sections),
            f'integrated_1_{last}':len(all_rows),f'unique_served_files_1_{last}':len(files),'originals_verified':len(originals),
            'duplicate_physical_files':duplicate_paths,'missing':sum(len(s['missing']) for s in sections),
            'conflicts_hidden':sum(len(s['conflicts']) for s in sections),f'all_local_files_2_{last}_verified':len(all_local_files),'protected_tables_unchanged':sorted(protected),
            'existing_registry_records_preserved':old_ledger_count,
            'concurrent_reading':json.loads(json.dumps(concurrent_reading,default=str)),
            'concurrent_history_additions':concurrent_additions,
            'existing_history_preserved':preserved,'section1_registry_records_retained':section1_rows,
            'formats':dict(Counter(Path(r['local_path']).suffix for _,r in all_rows)),
            'checked_at':datetime.now(timezone.utc).isoformat()}
    write_json(run/'integrity-report.json',report)
    # Reviewable point/paragraph mapping; no official text is rewritten.
    lines=[f"# Ілюстрації {'розділу' if first==last else 'розділів'} {label}",'', f'Редакція ПДР: 14.10.2026. Джерело: Green-Way / monolith.in.ua. Погодження та межі використання: [{slug}-permission.md]({slug}-permission.md).','',
           '| Розділ | Інтегровано | Текстових блоків | Відсутні | Конфлікти (приховані) | Файли / прив’язки |',
           '|---:|---:|---:|---:|---:|---|']
    for s in sections:lines.append(f"| {s['section']} | {s['integrated']} | {s['text_blocks']} | {len(s['missing'])} | {len(s['conflicts'])} | Перевірено |")
    lines.extend(['',f"Разом у {'розділі' if first==last else 'розділах'} {label}: **{sum(s['integrated'] for s in sections)}**; у розділах 1–{last}: **{len(all_rows)}**. Унікальних файлів відображення: **{len(files)}**. Повторне використання того самого знака в іншому пункті посилається на один файл.",'',
                  'JPEG та векторні SVG збережено без зміни байтів. PNG із SVG-обгорток вилучено без зміни зображення; статичні GIF переведено у PNG без втрат. Оригінали також збережено. Масштабні прев’ю та генеративний ШІ не використовувалися.','',
                  f"Незмінність перевірено для {len(protected)} захищених таблиць, включно з текстом ПДР, банком, відповідями та поясненнями; наявна історія та закладки профілів до початку роботи збережені."])
    if concurrent_reading:
        lines.extend(['','Один попередній профіль продовжував читання під час роботи; перше оновлення зафіксовано до першої міграції та тестів. Аудит зберіг актуальну позицію, не відновлював стару. Повна тотожність таблиці прогресу не підтверджена й не заявляється. Деталі: `database/generated/theory-illustrations/sections-34/concurrent-reading.json`.'])
    if concurrent_additions:
        lines.extend(['','Під час перевірок у живому застосунку додано нові записи навчання. Початкові рядки цих таблиць точно відповідають початковому відбитку після виключення лише нових рядків за часом створення. Нові записи не видалялися; подробиці — `concurrent_history_additions` у звіті аудиту.'])
    for s in sections:
        n=s['section'];rows=[r for section,r in all_rows if section==n]
        lines.extend(['',f'## Розділ {n}','',f"Першоджерело: https://green-way.com.ua/uk/dovidniki/pdr/rozdil-{42 if n==34 else n}",'',
                      'Розміри файлів (кількість): '+', '.join(f'{k}: {v}' for k,v in s['dimensions'].items())+'.','',
                      '| Пункт | Локатор абзацу | Ілюстрацій |', '|---|---|---:|'])
        counts=Counter((r['point_code'],r['locator']) for r in rows)
        for (point,locator),count in counts.items():lines.append(f'| {point} | {locator} | {count} |')
        for conflict in s['conflicts']:lines.extend(['',f"Приховано [{conflict['point_code']}]({conflict['source_url']}): {conflict['reason']}"])
        lines.extend(['',f'Повний реєстр із авторством, SHA-256 і точними абзацами: [section-{n}/registry.json](section-{n}/registry.json). Ручна перевірка: [section-{n}/review.json](section-{n}/review.json).'])
    (DOC/f'{slug}-report.md').write_text('\n'.join(lines)+'\n',encoding='utf8')
    print(json.dumps({k:v for k,v in report.items() if k not in ('sections','existing_history_preserved')},ensure_ascii=True))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--first-section',type=int,default=2)
    parser.add_argument('--last-section',type=int,default=11)
    parser.add_argument('--audit-concurrent-reading',action='store_true',help='Document a single pre-migration live-reader update without modifying it; default remains strict')
    args=parser.parse_args()
    if not 2<=args.first_section<=args.last_section<=34:parser.error('Expected sections 2–34')
    main(args.first_section,args.last_section,args.audit_concurrent_reading)
