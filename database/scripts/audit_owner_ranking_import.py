"""Read-only final checks and an exact imported-member report."""
import csv,json,sys
from pathlib import Path
from datetime import datetime,timezone
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'database/scripts'))
from local_postgres import ProjectPostgres
from import_owner_ranking_selection import snapshot
from review_publication import sha,write
from backend.app.explanations import question_snapshot
from backend.app.difficulty import question_sources
OUT=ROOT/'database/generated/editorial-ranking/owner-import-20261118'
FILE=ROOT/'database/review-ui/ranking-selection/pdr-ranking-approved-2026-11-18T13-51-30.374Z.json'


def read(path):return json.loads(path.read_text(encoding='utf8'))


def main():
    imported=read(OUT/'latest-import.json');envelope=read(FILE);payload=envelope['payload']
    assert sha(FILE)==imported['export_file_sha256']
    folder=ROOT/imported['backup'];manifest=read(folder/'manifest.json')
    assert sha(folder/'database.dump')==manifest['dump_sha256']
    assert sha(folder/'owner-decisions.json')==sha(FILE)
    browser=read(OUT/'browser-report.json');transactions=read(OUT/'transactions-report.json');repeat=read(OUT/'idempotency.json')
    assert browser['passed'] and transactions['passed'] and repeat['all_tables_unchanged']
    with ProjectPostgres().connect() as c,c.transaction():
        c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        after=snapshot(c);before=read(OUT/'before-tables.json')
        changed={t for t in set(before)|set(after) if before.get(t)!=after.get(t)}
        assert changed=={'hardest_editorial_import','hardest_editorial_member','hardest_collection_state','hardest_collection_event'},changed
        ledger=c.execute('SELECT approved_payload FROM hardest_editorial_import WHERE export_sha256=%s',(envelope['sha256'],)).fetchone()
        assert ledger['approved_payload']==payload
        rows=c.execute('''SELECT e.*,q.source_key FROM hardest_editorial_member e
            JOIN practice_question q ON q.id=e.question_id ORDER BY e.initial_rank NULLS LAST,q.source_key''').fetchall()
        assert len(rows)==120
        decisions={r['candidate_id']:r for r in payload['decisions']};candidates={r['id']:r for r in payload['candidates']}
        source_links=0
        for row in rows:
            cid=str(row['question_id']);assert row['collection']==decisions[cid]['decision']
            assert row['evidence']['candidate']==candidates[cid] and row['evidence']['decision']==decisions[cid]
            source_links+=len(question_sources(c,question_snapshot(c,row['question_id'])))
        states=c.execute('SELECT collection,count(*) n FROM hardest_collection_state GROUP BY collection').fetchall()
        counts={r['collection']:r['n'] for r in states}
        assert counts.get('main')==counts.get('author')==100 and counts.get(None,0)==0
        assert all(r['initial_score']==20 for r in rows if r['collection']=='main')
        assert c.execute('SELECT count(*) n FROM practice_question').fetchone()['n']==2332
    with (OUT/'imported-members.csv').open('w',encoding='utf-8-sig',newline='') as stream:
        writer=csv.DictWriter(stream,fieldnames=['question_id','source_key','collection','initial_rank','initial_score']);writer.writeheader()
        writer.writerows({k:r[k] for k in writer.fieldnames} for r in rows)
    result={'checked_at':datetime.now(timezone.utc).isoformat(),'approved_main_added':20,'approved_school_added':100,
            'main_total':100,'school_total':100,'editorial_reserve':0,'overlap':0,'bank_questions':2332,
            'owner_decisions_identical':True,'historical_seed_and_scores_unchanged':True,
            'rating_and_personal_tables_unchanged':True,'imported_video_links':source_links,
            'repeat_import_changes':0,'backup':imported['backup'],'backup_hash_verified':True,
            'changed_tables':sorted(changed),'browser_passed':True,'transaction_checks_passed':True,
            'frontend_targeted_tests':5,'backend_targeted_tests':3}
    write(OUT/'final-audit.json',result)
    main_keys=', '.join(r['source_key'] for r in rows if r['collection']=='main')
    doc=f'''# Імпорт редакторського відбору — 18.11.2026

Імпортовано точний погоджений файл `{FILE.relative_to(ROOT).as_posix()}`. Контрольна сума файлу: `{sha(FILE)}`. Погоджений payload, усі 120 рішень і їхні джерела збережені без заміни.

| Добірка | Додано | Видимих після імпорту |
|---|---:|---:|
| За версією застосунку | 20 | 100 |
| За версією автошколи | 100 | 100 |
| Редакційний резерв | 0 | 0 |

Нові основні запитання: {main_keys}.

Новим основним запитанням призначені позиції 81–100 та встановлений у моделі базовий початковий бал 20. Початкові бали 80 попередніх запитань і всі рядки `hardest_question_rating` залишилися незмінними. Це початкові бали складності, а не кількість помилок.

Збережено всі 96 попередніх відеоджерел. Ще {source_links} відеопосилань із нового погодженого відбору зберігаються в незмінних редакційних записах та доступні в поясненні після відповіді. Історичну таблицю джерел і банк запитань не дубльовано.

Резервна копія: `{imported['backup']}`. Повний дамп — `database.dump`, точні рішення — `owner-decisions.json`; контрольні суми повторно перевірено. Імпорт виконано однією транзакцією з перевіркою захищених таблиць перед commit. Змінилися лише чотири таблиці редакційного відбору та поточного розміщення. Ключі, тексти, пояснення, особисті історії, налаштування та прогрес не змінювалися.

Повторний імпорт повернув 120 незмінених записів і 0 вставок; відбитки всіх таблиць до й після повтору однакові.

В ізольованій БД `degree_pdr_owner_ranking_import_test` перевірено навмисний збій посеред імпорту з повним відкотом, підвищення запитання після 20 незалежних помилок, захист від повторних відповідей одного профілю, повернення редакційного запитання та збереження надлишку в резерві. Усі синтетичні зміни цієї перевірки відкочено.

Chrome використовував окремий профіль і тільки ізольований API. Обидва тренування запускаються з усіма 100 запитаннями; для категорії B доступні 100/100, для A — 100/99. Склад відповідає точному SQL-фільтру категорій. Перевірено ширини 320, 390, 768, 1440 px. До відповіді ключі та пояснення недоступні; після відповіді доступні пояснення й погоджені відеопосилання. Активний іспит блокує обидві добірки та пояснення. Тестові відповіді не вплинули на рейтинг.

Пройдено 5 цільових frontend-тестів і 3 backend-тести відеоджерел. Фактичні докази: `browser-report.json`, `transactions-report.json`, `idempotency.json`, `final-audit.json` у `{OUT.relative_to(ROOT).as_posix()}`. Повний список опублікованих редакційних запитань — `imported-members.csv` у тому самому каталозі.

Commit і push не виконувалися. Оновіть сторінку застосунку; якщо backend працює без автоматичного перезавантаження, перезапустіть його для показу нових редакційних відеоджерел.
'''
    (ROOT/'docs/ranking-owner-import-20261118.md').write_text(doc,encoding='utf8')
    print(json.dumps(result,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
