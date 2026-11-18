"""Save the reviewed archive mappings, never editorial membership approvals.

OCR is a discovery aid. This explicit record follows visual comparison of the
62 image pairs, all screenshot counters, full/visible answer options, and exact
text comparisons for questions without images. Partial/ambiguous cases stay held.
No database writes.
"""
import json,hashlib,shutil
from html import escape
from pathlib import Path
from datetime import datetime,timezone

ROOT=Path(__file__).resolve().parents[2]
FOLDER=ROOT/'database/generated/ranking-screens/20261118'
UI=ROOT/'database/review-ui/ranking-selection'

# Tesseract read the leading 5 as 9. Each correction was read from the actual
# header contact sheet; these are source-list positions, NOT bank identifiers.
COUNTER_CORRECTIONS={31:51,35:58,41:50,48:59,56:52,61:56,65:53,75:55,77:54,89:57}
HOLDS={
    2:('Обрізано нижню частину списку відповідей: на скриншоті видно 80, 90 та 110 км/год, але не можна перевірити четвертий варіант 130 км/год.',['12:5']),
    10:('Нижній варіант відповіді частково перекритий панеллю. Формулювання і знак вказують на 33:43, яке вже є в основному списку; повний набір варіантів зі скриншота не підтверджено.',['33:43']),
    39:('У банку є два запитання з дослівно однаковими текстом і всіма варіантами, без ілюстрації: 37:19 та 37:34. На скриншоті немає номера банку, який дозволив би їх розрізнити.',['37:19','37:34']),
    46:('Частину нижніх варіантів перекрито панеллю: не можна звірити всі чотири відстані 20/40/50/100 м. Збіг формулювання та ілюстрації не замінює повної перевірки варіантів.',['9:5']),
    55:('На скриншоті видно лише перші чотири варіанти; п’ятий варіант банкy не видно. Ілюстрація та видимі варіанти відповідають 15:47, але відповідність повного набору ще потребує перевірки.',['15:47']),
    95:('Нижні варіанти відповіді перекрито панеллю: неможливо повністю звірити варіанти 4 і 5. Ілюстрація вказує на 15:3, проте неповний набір відповідей залишено для уточнення.',['15:3']),
}


def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def write(path,value):path.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf8')


def coverage_html(report,bank):
    """Read-only evidence for all 126 source positions, including actual gaps."""
    by_key={q['source_key']:q for q in bank['questions']}
    labels={'candidate':'Кандидат для відбору','already_main':'Уже в основному списку',
        'needs_review':'Потрібно уточнити відповідність','missing_screenshot':'Скриншот відсутній'}
    rows=[]
    for row in report['coverage']:
        status=row['status'];key=row.get('source_key');q=by_key.get(key)
        content=[]
        if q:content.append('<p>'+escape(q['body'])+'</p>')
        if row.get('reason'):content.append('<p>'+escape(row['reason'])+'</p>')
        if row.get('screenshot'):
            path='../../generated/ranking-screens/20261118/source/'+row['screenshot']
            content.append('<p><a target="_blank" rel="noopener" href="'+escape(path,quote=True)+'">Оригінальний скриншот</a></p>')
        if q and status=='candidate':content.append(f'<p><a href="index.html#question/{q["id"]}">Відкрити картку відбору</a></p>')
        possible=row.get('possible_source_keys',[])
        if possible:
            content.append('<p>Можливі номери: '+escape(', '.join(possible))+'. Остаточної відповідності не встановлено.</p>')
        # Provide exact bank material for ambiguous cases and already seeded
        # questions, without accidentally adding an approval action for them.
        for reference in ([key] if status=='already_main' else possible):
            candidate=by_key[reference]
            content.append('<details><summary>Запис банку '+escape(reference)+'</summary><p>'+escape(candidate['body'])+'</p>')
            for im in candidate['images']:content.append('<img loading="lazy" src="'+escape(im['path'],quote=True)+'" alt="Ілюстрація запису '+escape(reference)+'">')
            content.append('<ol>')
            for option in candidate['options']:content.append('<li>'+escape(option['body'])+'</li>')
            correct=next(o for o in candidate['options'] if o['is_correct'])
            content.append('</ol><p>Чинний ключ: №'+str(correct['ordinal'])+' — '+escape(correct['body'])+'</p><h3>Пояснення</h3>')
            content.extend('<p>'+escape(p)+'</p>' for p in candidate['explanation'].split('\n\n') if p.strip())
            content.append('</details>')
        if row.get('duplicate_files'):content.append('<p class="muted">Точні дублікати цього знімка: '+escape(', '.join(row['duplicate_files']))+'</p>')
        rows.append(f'<tr data-status="{status}"><td>{row["source_position"]}</td><td>{escape(key or "—")}</td><td>{labels[status]}</td><td>'+''.join(content)+'</td></tr>')
    missing=', '.join(map(str,report['missing_positions']))
    html='''<!doctype html><html lang="uk"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Перевірка 126 позицій</title>
<style>*{box-sizing:border-box}body{font:16px/1.6 system-ui,sans-serif;background:#f6f6f8;color:#222;margin:0}main{max-width:1150px;margin:auto;padding:20px 14px 70px}h1{font-size:26px}h3{font-size:17px}a{color:#b21e32;overflow-wrap:anywhere}header{background:white;border:1px solid #ddd;border-radius:12px;padding:18px;margin-bottom:18px}table{width:100%;border-collapse:collapse;table-layout:fixed;background:white}th,td{padding:12px 10px;text-align:left;border:1px solid #ddd;vertical-align:top;overflow-wrap:anywhere}th{background:#fff1f3}th:first-child{width:70px}th:nth-child(2){width:100px}th:nth-child(3){width:160px}td p{margin:0 0 12px}td img{display:block;max-width:100%;height:auto}td li{margin:8px 0}details{margin:12px 0}summary{cursor:pointer}select{font:inherit;max-width:100%;padding:10px;border:1px solid #bbb;border-radius:8px}.muted{color:#666;font-size:14px}[hidden]{display:none!important}@media(max-width:600px){thead{display:none}table,tbody,tr,td{display:block;width:100%}tr{margin-bottom:16px;border:1px solid #ddd;border-radius:10px;overflow:hidden}td{border:0;padding:8px 14px}td:first-child{background:#fff1f3;font-weight:600}td:first-child:before{content:'Позиція '}td:nth-child(2):before{content:'Номер банку: '}td:nth-child(3){color:#a21b30}h1{font-size:22px}}</style>
<main><header><a href="index.html">← Редакторський відбір</a><h1>Перевірка 126 позицій</h1>
<p>В архіві 110 файлів: 105 різних скриншотів і 5 точних дублікатів. До форми перенесено 84 нові кандидати; 15 уже є в основному списку, 6 відповідностей залишено на уточнення.</p>
<p>Відсутні 21 позиція: '''+missing+'''. Лічильник «… / 126» описує вихідну добірку; це не номер запитання в банку.</p>
<p>Редакторських погоджень не створено. Спірні відповідності та відсутні знімки не можна вибрати через цю сторінку.</p>
<label>Показати <select id="status"><option value="all">Усі 126 позицій</option><option value="candidate">Кандидати для відбору</option><option value="already_main">Уже в основних</option><option value="needs_review">Потребують уточнення</option><option value="missing_screenshot">Відсутні скриншоти</option></select></label><p id="count" aria-live="polite">Позицій: 126</p></header>
<table><thead><tr><th>Позиція</th><th>Номер банку</th><th>Стан</th><th>Матеріали</th></tr></thead><tbody>'''+''.join(rows)+'''</tbody></table></main>
<script>document.getElementById('status').onchange=e=>{let n=0;document.querySelectorAll('tbody tr').forEach(row=>{row.hidden=e.target.value!=='all'&&row.dataset.status!==e.target.value;if(!row.hidden)n++;});document.getElementById('count').textContent='Позицій: '+n;};</script></html>'''
    (UI/'source-coverage.html').write_text(html,encoding='utf8')


def main():
    bank=json.loads((UI/'bank.json').read_text(encoding='utf8'));questions={q['id']:q for q in bank['questions']}
    inventory=json.loads((FOLDER/'inventory.json').read_text(encoding='utf8'))
    rows=json.loads((FOLDER/'image-matches.json').read_text(encoding='utf8'))
    counters=json.loads((FOLDER/'header-positions.json').read_text(encoding='utf8'))
    assert len(rows)==105 and len(inventory['files'])==110
    archive=Path(inventory['archive'])
    assert archive.is_file() and sha(archive)==inventory['archive_sha256']
    for item in inventory['files']:
        assert sha(FOLDER/'source'/item['name'])==item['sha256']
    assert all((FOLDER/'contacts'/f'images-{n:02}.jpg').is_file() for n in range(11))
    baseline=set(q['id'] for q in bank['questions'] if q['existing_main'])
    groups={}
    for item in inventory['files']:groups.setdefault(item['sha256'],[]).append(item['name'])
    positions={};candidates=[];review=[]
    for index,row in enumerate(rows):
        position=COUNTER_CORRECTIONS.get(index,counters[index]['position'])
        assert position not in positions and 1<=position<=126
        screenshot=FOLDER/'source'/row['file'];assert sha(screenshot)==row['screenshot_sha256']
        path='../../generated/ranking-screens/20261118/source/'+row['file']
        common={'source_position':position,'source':f'Архів скрин.rar · позиція {position}/126 · {row["file"]}',
            'screenshot_path':path,'screenshot_sha256':row['screenshot_sha256'],'archive_sha256':inventory['archive_sha256']}
        if index in HOLDS:
            reason,keys=HOLDS[index]
            candidate={**common,'mapping_status':'needs_review','reason':reason,'possible_source_keys':keys}
            status='needs_review'
        else:
            q=questions[row['matches'][0]['id']]
            proof={'status':'verified','method':'text_options_and_visual_image_review','question_sha256':q['question_sha256'],
                'question_text_checked':True,'all_options_checked':True,'image_checked':True,
                'independent_expert_review':False,'reviewer':'codex:archive-mapping-20261118',
                'note':'Номер визначено за текстом, варіантами й зображенням банку, а не за лічильником скриншота. Редакторське рішення щодо добірки ще не прийнято.'}
            candidate={**common,'question_id':q['id'],'source_key':q['source_key'],'body':q['body'],
                'options':[{'ordinal':o['ordinal'],'body':o['body']} for o in q['options']],
                'images':[{'sha256':im['sha256']} for im in q['images']],
                'mapping_method':'reviewed_screenshot','mapping_review':proof}
            status='already_main' if q['id'] in baseline else 'candidate'
        candidates.append(candidate)
        entry={'source_position':position,'status':status,'source_key':candidate.get('source_key'),
            'possible_source_keys':candidate.get('possible_source_keys',[]),'reason':candidate.get('reason'),
            'screenshot':row['file'],'screenshot_sha256':row['screenshot_sha256'],
            'duplicate_files':groups[row['screenshot_sha256']][1:]}
        positions[position]=entry;review.append(entry)
    coverage=[positions.get(i,{'source_position':i,'status':'missing_screenshot','source_key':None,
        'reason':'Цієї позиції немає серед знімків у наданому архіві. Номер банку не визначено.'}) for i in range(1,127)]
    missing=[r['source_position'] for r in coverage if r['status']=='missing_screenshot']
    assert len(missing)==21
    # Keep the old artifact byte-for-byte; do not touch user decision exports.
    backup=FOLDER/'review-ui-before';backup.mkdir(exist_ok=True)
    for name in ('index.html','bank.json','build-report.json'):
        if (UI/name).is_file() and not (backup/name).exists():shutil.copy2(UI/name,backup/name)
    envelope={'format':'pdr-screenshot-candidates/1','archive_sha256':inventory['archive_sha256'],
        'target_source_questions':126,'source_question_count':105,'missing_positions':missing,
        'candidates':sorted(candidates,key=lambda r:r['source_position'])}
    write(UI/'screenshot-candidates.json',envelope)
    report={'created_at':datetime.now(timezone.utc).isoformat(),'archive_sha256':inventory['archive_sha256'],
        'archive_files':110,'unique_screenshots':105,'duplicate_files':5,'target_source_questions':126,
        'missing_positions':missing,'ready_candidates':sum(r['status']=='candidate' for r in coverage),
        'already_main':sum(r['status']=='already_main' for r in coverage),'needs_review':len(HOLDS),
        'new_editorial_approvals':0,'database_writes':0,'coverage':coverage}
    assert (report['ready_candidates'],report['already_main'],report['needs_review'])==(84,15,6)
    write(FOLDER/'mapping-review.json',report);write(UI/'source-coverage.json',report)
    coverage_html(report,bank)
    lines=['# Зіставлення скриншотів із банком','',
        'Архів: `'+inventory['archive']+'`.',
        'SHA-256: `'+inventory['archive_sha256']+'`.',
        '', '110 файлів → 105 різних знімків; 5 точних файлових дублікатів. Лічильники на знімках мають знаменник 126, але не підтверджують наявність усіх 126 файлів.',
        '', '84 нові кандидати, 15 уже в основному списку, 6 неостаточних відповідностей. Редакторських погоджень не створено; робоча БД не змінювалася.',
        '', 'Відсутні позиції: '+', '.join(map(str,missing))+'. Номер банку для них не визначався.',
        '', '| Позиція у вихідній добірці | Номер банку | Стан | Скриншот |', '|---:|---|---|---|']
    for row in coverage:
        lines.append(f'| {row["source_position"]} | {row.get("source_key") or "/".join(row.get("possible_source_keys",[])) or "—"} | {row["status"]} | {row.get("screenshot") or "—"} |')
    lines.extend(['','## Неостаточні відповідності',''])
    lines.extend(f'- Позиція {r["source_position"]}: {r["reason"]}' for r in coverage if r['status']=='needs_review')
    lines.extend(['', 'Для зіставлення використано повний текст, усі доступні варіанти та оригінальну ілюстрацію банку. Неповні скриншоти не доповнювалися припущеннями. OCR та комп’ютерне зіставлення зображень були допоміжними засобами; незалежної експертної перевірки не заявлено.',
        '', 'Копію попереднього HTML та JSON збережено в `review-ui-before`. Рішення користувача не змінювалися.'])
    (UI/'SCREENSHOT-MATCHING-REPORT.md').write_text('\n'.join(lines)+'\n',encoding='utf8')
    print(json.dumps({k:v for k,v in report.items() if k!='coverage'},ensure_ascii=False,indent=2))


if __name__=='__main__':main()
