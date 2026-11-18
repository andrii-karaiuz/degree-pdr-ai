"""Add reviewed video sources to the existing offline queue, never to SQL."""
import csv,hashlib,html,json
from pathlib import Path
from hardest_video_inventory import ROOT,write
from analyze_additional_ranking_video import OUT,VIDEO,BANK,PRIVATE

UI=BANK.parent


def esc(s):return html.escape(str(s),quote=True)
def clock(t):
    s=int(t);return f'{s//3600:02}:{s%3600//60:02}:{s%60:02}'


def main():
    reviewed=json.loads((OUT/'reviewed-mapping.json').read_text(encoding='utf8'))
    additions=json.loads((OUT/'video-candidates.json').read_text(encoding='utf8'))['candidates']
    target=UI/'ranking-candidates.json'
    previous=json.loads((target if target.exists() else UI/'screenshot-candidates.json').read_text(encoding='utf8'))
    rows=previous['candidates']
    # Rebuilding this input is idempotent, including the ambiguous alternatives.
    known={(r.get('question_id'),r.get('youtube_id'),r.get('video_position')) for r in rows if r.get('youtube_id')}
    rows+=[r for r in additions if (r['question_id'],r['youtube_id'],r['video_position']) not in known]
    write(target,{'format':'pdr-ranking-candidates/1','sources':['screenshot-candidates.json',VIDEO],
        'new_editorial_approvals':0,'candidates':rows})
    bank=json.loads(BANK.read_text(encoding='utf8'));by={q['source_key']:q for q in bank['questions']}
    baseline=set(r['question_id'] for r in bank['baseline_main'])
    summary=reviewed['summary'];positions=sorted(reviewed['records']+reviewed['unresolved'],key=lambda x:x['video_position'])
    old=json.loads((UI/'screenshot-candidates.json').read_text(encoding='utf8'))['candidates']
    old_ids={r.get('question_id') for r in old}
    new_records=[r for r in reviewed['records'] if not r['already_main']]
    summary.update(already_in_editor_queue=sum(r['question_id'] in old_ids for r in new_records),
        newly_added_unambiguous_candidates=sum(r['question_id'] not in old_ids for r in new_records),
        editorial_queue_unique_ids=len({r.get('question_id') for r in rows if r.get('question_id') is not None and r['question_id'] not in baseline}))
    lines=['# Нове відео — зіставлення з банком','',f'Джерело: https://www.youtube.com/watch?v={VIDEO}',
        f'Назва: {summary["title"]}',f'Тривалість за FFprobe: {summary["duration_seconds"]} с (2:17:02.754).','',
        '| Показник | Кількість |','|---|---:|',
        f'| Позицій запитань у відео | {summary["source_positions"]} |',
        f'| Однозначно зіставлених унікальних ID | {summary["unique_mapped_ids"]} |',
        f'| Уже в основних 80 | {summary["already_main_unique"]} |',
        f'| Нових унікальних ID поза основними 80 | {summary["new_unique_ids"]} |',
        f'| Позицій із неоднозначним ID | {summary["unresolved_positions"]} |',
        f'| Додаткових повторних відкриттів у відео | {summary["repeated_question_visits"]} |',
        f'| Повторів ID між різними позиціями списку | {summary["repeated_ids_across_distinct_source_positions"]} |','',
        '74 нових підтверджених запитання достатньо для 20 вільних місць. Автоматичного відбору немає.',
        'Із них 10 уже були кандидатами зі скриншотів: їм додано відеоджерело. 64 додано як нові картки. Дві альтернативи для позиції 43 показано окремо; це не два підтверджені запитання відео.',
        '',summary['timestamp_precision'],
        'Перевірено всі 100 позицій навігатора, 822 кадри (крок 10 с), усі доступні українські субтитри та локальні аудіовибірки для кожної позиції. Самі правильні відповіді автора відео не використовувалися як ключі банку.',
        '', '| Позиція | Номер банку | question_id | Видимий кадр | Стан |','|---:|---|---|---|---|']
    html_rows=[];csv_rows=[]
    for r in positions:
        keys=[r['source_key']] if r.get('source_key') else r['possible_source_keys']
        status='Уже в основних 80' if r.get('already_main') else 'Новий кандидат' if r.get('source_key') else 'Вибір ID редактором'
        at=r['evidence_seconds'];url=f'https://www.youtube.com/watch?v={VIDEO}&t={int(at)}s'
        question_ids=[str(by[key]['id']) for key in keys]
        lines.append(f'| {r["video_position"]} | {" / ".join(keys)} | {" / ".join(question_ids)} | [{clock(at)}]({url}) | {status} |')
        csv_rows.append({'video_position':r['video_position'],'source_key':' / '.join(keys),
            'question_id':' / '.join(question_ids),'timestamp_seconds':at,'youtube_url':url,'status':status})
        body=[]
        for key in keys:
            q=by[key];body.append(f'<h3>{esc(key)}</h3><p>{esc(q["body"])}</p>')
            for im in q['images']:body.append(f'<img loading="lazy" src="{esc(im["path"])}" alt="Ілюстрація {esc(key)}">')
            body.append('<ol>'+''.join(f'<li>{esc(o["body"])}</li>' for o in q['options'])+'</ol>')
            correct=next(o for o in q['options'] if o['is_correct'])
            body.append(f'<p>Ключ банку: №{correct["ordinal"]} — {esc(correct["body"])}</p>')
            body.append('<div>'+''.join(f'<p>{esc(t)}</p>' for t in q.get('explanation','').split('\n\n') if t.strip())+'</div>')
            if q['id'] not in baseline:body.append(f'<a href="index.html#question/{q["id"]}">Відкрити для відбору</a>')
        if r.get('reason'):body.insert(0,f'<p>{esc(r["reason"])}</p>')
        html_rows.append(f'<article><h2>Позиція {r["video_position"]} · {esc(status)}</h2><p><a target="_blank" rel="noopener" href="{esc(url)}">Відео {clock(at)}</a> · <a target="_blank" rel="noopener" href="{esc(r["frame_path"])}">Перевірений кадр</a></p><details><summary>Повний запис банку</summary>'+''.join(body)+'</details></article>')
    lines+=['','Неоднозначність: позиція 43 має два повністю однакові записи 30:13 та 56:21. Унікальний question_id за відео визначити неможливо. Ні один із них не включено до 74 підтверджених нових ID.']
    (UI/'VIDEO-PgW2PEgoUnA-REPORT.md').write_text('\n'.join(lines)+'\n',encoding='utf8')
    with (UI/'video-PgW2PEgoUnA-mapping.csv').open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=list(csv_rows[0]));writer.writeheader();writer.writerows(csv_rows)
    document='''<!doctype html><html lang="uk"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Зіставлення нового відео</title><style>*{box-sizing:border-box}body{font:16px/1.6 system-ui,sans-serif;background:#f6f6f8;margin:0;color:#222}main{max-width:1000px;margin:auto;padding:20px 14px}header,article{background:#fff;border:1px solid #ddd;border-radius:12px;padding:18px;margin-bottom:14px}h1{font-size:26px}h2{font-size:20px}a{color:#b21e32}img{max-width:100%;height:auto}p{white-space:pre-line}summary{cursor:pointer}li{margin:10px 0}</style><main><header><a href="index.html">← Редакторський відбір</a><h1>Зіставлення нового відео</h1><p>100 позицій · 99 однозначних відповідників · 25 уже в основних · 74 нових · 1 неоднозначний ID.</p><p>Для 20 місць достатньо. Нічого не погоджено автоматично.</p><p>Таймкоди позначають перевірений видимий кадр; крок перегляду — 10 секунд.</p><a href="index.html#video/PgW2PEgoUnA">Кандидати з нового відео</a></header>'''+''.join(html_rows)+'</main></html>'
    (UI/'video-PgW2PEgoUnA-report.html').write_text(document,encoding='utf8')
    write(OUT/'comparison-report.json',summary)
    progress=json.loads((OUT/'progress.json').read_text(encoding='utf8'))
    progress.update(stage='mapping_and_queue_prepared',comparison=summary,source_sha256=hashlib.sha256((PRIVATE/'source.mp4').read_bytes()).hexdigest(),
        candidate_file='database/review-ui/ranking-selection/ranking-candidates.json')
    write(OUT/'progress.json',progress)
    print(json.dumps(summary,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
