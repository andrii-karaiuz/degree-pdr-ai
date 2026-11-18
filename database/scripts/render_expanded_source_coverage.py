"""Render a read-only 126-position audit for the expanded screenshot archive."""
import html,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];UI=ROOT/'database/review-ui/ranking-selection';F=ROOT/'database/generated/ranking-screens/20261118'

def esc(v):return html.escape(str(v),quote=True)
def main():
 report=json.loads((F/'expanded-mapping-review.json').read_text(encoding='utf8'));bank=json.loads((UI/'bank.json').read_text(encoding='utf8'));by={q['source_key']:q for q in bank['questions']}
 rows=[]
 for row in report['coverage']:
  status=row['status'];key=row.get('source_key');body=[]
  if key and key in by:
   q=by[key];body.append(f'<p><b>{esc(q["body"])}</b></p>')
   body.append('<ol>'+''.join(f'<li>{esc(o["body"])}</li>' for o in q['options'])+'</ol>')
   body.append(f'<p>Чинний ключ: №{next(o["ordinal"] for o in q["options"] if o["is_correct"])}</p>')
   if q.get('explanation'):body.append('<details><summary>Пояснення</summary>'+''.join(f'<p>{esc(x)}</p>' for x in q['explanation'].split('\n\n') if x.strip())+'</details>')
  if row.get('reason'):body.append(f'<p>{esc(row["reason"])}</p>')
  if row.get('possible_source_keys'):body.append('<p>Можливі номери: '+esc(', '.join(row['possible_source_keys']))+'</p>')
  if row.get('screenshot'):
   path='../../generated/ranking-screens/20261118/source/'+row['screenshot'];body.append(f'<p><a target="_blank" rel="noopener" href="{esc(path)}">Відкрити скриншот</a></p>')
  if status=='candidate' and key in by:body.append(f'<p><a href="index.html#question/{by[key]["id"]}">Відкрити картку відбору</a></p>')
  rows.append(f'<tr data-status="{esc(status)}"><td>{row["source_position"]}</td><td>{esc(key or "—")}</td><td>{esc(status)}</td><td>'+''.join(body)+'</td></tr>')
 missing=', '.join(map(str,report['missing_positions']))
 doc='''<!doctype html><html lang="uk"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Аудит 126 позицій</title><style>
*{box-sizing:border-box}body{font:16px/1.6 system-ui,sans-serif;background:#f6f6f8;color:#222;margin:0}main{max-width:1200px;margin:auto;padding:20px 14px 70px}header{background:white;border:1px solid #ddd;border-radius:12px;padding:18px;margin-bottom:18px}a{color:#b21e32}table{width:100%;border-collapse:collapse;background:white;table-layout:fixed}th,td{padding:10px;border:1px solid #ddd;vertical-align:top;overflow-wrap:anywhere}th{background:#fff1f3}th:first-child{width:70px}th:nth-child(2){width:100px}th:nth-child(3){width:140px}select{font:inherit;padding:9px;border:1px solid #aaa;border-radius:8px}details{margin:10px 0}@media(max-width:650px){thead{display:none}table,tbody,tr,td{display:block;width:100%}tr{margin-bottom:14px;border:1px solid #ddd;border-radius:10px;overflow:hidden}td{border:0;padding:8px 12px}td:first-child{background:#fff1f3;font-weight:600}td:first-child:before{content:'Позиція '}td:nth-child(2):before{content:'Номер: '}td:nth-child(3){color:#a21b30}}
</style><main><header><a href="index.html">← Редакторський відбір</a><h1>Аудит 126 позицій</h1><p>Актуальний архів: '''+esc(report['archive_files'])+''' файлів, '''+esc(report['unique_screenshots'])+''' різних знімків. Покрито '''+esc(126-len(report['missing_positions']))+''' із 126 позицій; відсутня: '''+esc(missing)+'''. Нові кандидати: '''+esc(report['ready_candidates'])+'''; вже в основному: '''+esc(report['already_main'])+'''; уточнення: '''+esc(report['needs_review'])+'''.</p><p>Позиція на скриншоті не є номером банку. PostgreSQL не змінювався, рішення редактора не створювалися.</p><label>Фільтр <select id="filter"><option value="all">Усі</option><option value="candidate">Кандидати</option><option value="already_main">Вже в основному</option><option value="needs_review">Потребують уточнення</option><option value="missing_screenshot">Відсутній скриншот</option></select></label><p id="count">Позицій: 126</p></header><table><thead><tr><th>Позиція</th><th>Банк</th><th>Стан</th><th>Докази та матеріали</th></tr></thead><tbody>'''+''.join(rows)+'''</tbody></table></main><script>filter.onchange=e=>{let n=0;document.querySelectorAll('tbody tr').forEach(r=>{r.hidden=e.target.value!=='all'&&r.dataset.status!==e.target.value;if(!r.hidden)n++});count.textContent='Позицій: '+n}</script></html>'''
 (UI/'source-coverage.html').write_text(doc,encoding='utf8');print('Rendered',UI/'source-coverage.html')
if __name__=='__main__':main()
