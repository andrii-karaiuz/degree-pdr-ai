"""Run the full pilot analysis on a local administrative JSON export."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from uuid import uuid4

from analysis import VERSION, analyze
from figures import render_figures
from reports import report, workbook
from statistics_pilot import comparisons, sensitivity, summarize

HERE=Path(__file__).resolve().parents[1]


def unique_object(values):
    result={}
    for key,value in values:
        if key in result:raise ValueError(f'Повторний ключ у JSON: {key}')
        result[key]=value
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input',type=Path,help='Адміністративний JSON або псевдонімізований READ ONLY зріз')
    parser.add_argument('--registry',type=Path,help='Приватні мітки походження учасників та технічних проходжень')
    parser.add_argument('--final',action='store_true',help='Включати лише учасників, підтверджених організатором')
    args=parser.parse_args()
    if args.final and not args.registry:parser.error('--final потребує приватного реєстру походження')
    raw=args.input.read_bytes()
    data=json.loads(raw.decode('utf-8-sig'),object_pairs_hook=unique_object,
        parse_constant=lambda value:(_ for _ in ()).throw(ValueError(f'Некоректне число JSON: {value}')))
    registry=json.loads(args.registry.read_text(encoding='utf-8-sig'),object_pairs_hook=unique_object) if args.registry else None
    analysis=analyze(data,registry,final=args.final)
    results=analysis['results']; complete=[r for r in results if r['review_in_analysis']]
    summaries=summarize(results);tests=comparisons(complete);checks=sensitivity(results)
    stamp=datetime.now(timezone.utc);tag=stamp.strftime('%Y%m%dT%H%M%SZ')+'-'+uuid4().hex[:8]
    out=HERE/'output'/tag;out.mkdir(parents=True,exist_ok=False)
    figure_dir=HERE/'figures'/tag
    manifest=dict(analysis_version=VERSION,run_id=tag,created_at=stamp.isoformat(),
        status='Підтверджений зріз' if args.final else 'Проміжний звіт',final=args.final,
        protocol=data['protocol'],export_version=data['export_schema_version'],
        source_timestamp=data.get('snapshot',{}).get('captured_at','Дата зрізу відсутня в експорті'),
        source_projection=data.get('source_projection','admin_json'),source_sha256=hashlib.sha256(raw).hexdigest(),
        web_telemetry_release=data.get('web_telemetry_release'),web_review_release=data.get('web_review_release'),
        registry_supplied=bool(registry),eligible_participants=len({r['participant'] for r in results if r['baseline_in_analysis']}),
        complete_reviews=len(complete),matched_questions=len(analysis['pairs']),quality_issues=len(analysis['quality']))
    fig=render_figures(figure_dir,analysis,status=manifest['status'])
    workbook(out/'experiment-results.xlsx',analysis,manifest,summaries,tests,checks)
    report(out/'experiment-report-uk.docx',figure_dir,fig,analysis,manifest,summaries,tests,checks)
    manifest.update(figures_directory=figure_dir.relative_to(HERE).as_posix(),figures=len(fig),
        exclusions_by_reason=dict(Counter(row['reason'] for row in analysis['exclusions'])),
        cf_comparisons=[{key:row[key] for key in ('method','contrast','n','p','note')} for row in tests],status_build='complete')
    (out/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
    (out/'figure-index.json').write_text(json.dumps(fig,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'output':str(out),'figures':str(figure_dir),'participants':manifest['eligible_participants'],
        'reviews':len(complete),'matched_questions':len(analysis['pairs']),'quality_issues':len(analysis['quality'])},ensure_ascii=True))


if __name__=='__main__':
    main()
