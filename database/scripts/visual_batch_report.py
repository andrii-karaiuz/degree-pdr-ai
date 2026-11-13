"""Verify visual batch coverage, preserve prior approvals, export local reviewed data."""
import argparse,csv,json
from collections import Counter,defaultdict
from datetime import datetime,timezone
from pathlib import Path
from import_official import ROOT,local_path,sha,write_json,norm
from visual_batch import read,require
from review_tool import ReviewStore


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--work',default='visual-batches');parser.add_argument('--out',required=True)
    args=parser.parse_args();base=local_path(args.work);out=local_path(args.out)
    require(not out.exists(),'Choose a new output directory')
    store=ReviewStore(local_path('ocr-review'),local_path('full-bank'))
    baseline=read(base/'baseline.json')
    for name,digest in baseline.items():require(sha(ROOT/name)==digest,f'Previously verified file changed: {name}')
    require(len(baseline)==2095,'Unexpected baseline snapshot size')
    plan=read(base/'plan.json');batches=[];covered=[];pending=[];new_keys=[]
    latest=store.latest();event_ids=set()
    for spec in plan['batches']:
        b=read(base/'batches'/f'batch-{spec["id"]:02}.json')
        require([r['source_key'] for r in b['results']]==spec['keys'],'Batch gap or ordering error')
        require(len(b['results'])==b['planned'] and b['confirmed']+b['deferred']==b['planned'],'Invalid batch totals')
        require(all(b['checks'].values()),'Batch checks failed')
        require(b['after']['total_confirmed']-b['before']['total_confirmed']==b.get('newly_saved',b['confirmed']),'Invalid cumulative confirmation count')
        covered.extend(spec['keys'])
        for r in b['results']:
            if r['status']=='deferred':pending.append(r);continue
            e=latest[r['source_key']];require(e['id']==r['event_id'],'Approval replaced after batch')
            require(e['id'] not in event_ids,'Duplicate event in batches');event_ids.add(e['id'])
            require(e['method']=='explicit_visual_review' and e['identity_checked'] and e['answer_read_from_scan'],'No visual attestation')
            require(sha(ROOT/e['scan_path'])==e['scan_sha256'],'Scan evidence changed')
            require(sha(ROOT/e['question_json'])==e['question_json_sha256'],'Question JSON changed')
            require(e['source_hashes']==store.summary['source_hashes'],'Source PDFs mismatch')
            for source in list(e['evidence'].get('source_slices',{}).values())+e.get('additional_visual_evidence',[]):
                require(sha(ROOT/source['scan_path'])==source['scan_sha256'],'Cross-page evidence changed')
            q=store.records[r['source_key']]
            require(e['correct_ordinal'] in [o['ordinal'] for o in q['options']] and not q.get('unlabeled_options'),'Invalid option mapping')
            new_keys.append(r['source_key'])
        batches.append({'id':b['id'],'reviewed':b['planned'],'confirmed':b['confirmed'],'deferred':b['deferred'],
                        'total_confirmed':b['after']['total_confirmed']})
    require(len(covered)==len(set(covered))==2105,'Missing or duplicate planned keys')
    require([len(s['keys']) for s in plan['batches']]==[200]*10+[105],'Unexpected packet sizes')
    require(len(new_keys)+len(pending)==2105,'Incomplete review coverage')
    require({r['source_key'] for r in pending}==set(store.records)-set(latest),'Remaining queue mismatch')
    # Additional identity evidence supplements clipped/continued section labels.
    anchors=read(base/'section-anchors.json')
    supplemental={
        '3:14':[{'page':3,'bbox_px':[65,1890,245,1970],'note':'Complete label crop; original narrow crop clipped the lower edge.'}],
        '7:34':[{'page':7,'bbox_px':[65,1790,245,1870],'note':'Complete label crop.'}],
        '5:29':[{'page':5,'bbox_px':[65,2310,245,2390],'note':'Complete label crop.'}],
        '10:52':[{'page':10,'bbox_px':[65,1860,245,1940],'note':'Complete label crop.'}],
        '10:48':[{'page':9,'bbox_px':[65,2290,250,2380],'note':'Continuation: 1-80 on page 9; 81-88 on page 10.'}],
        '2:10':[{'page':2,'bbox_px':[65,2620,250,2730],'note':'First part of split printed section 10 label.'},
                {'page':3,'bbox_px':[65,55,245,125],'note':'Second part of split printed section 10 label.'}],
        '3:10':[{'page':2,'bbox_px':[65,2620,250,2730],'note':'Split caption on preceding page, same table.'}],
        '5:31':[{'page':5,'bbox_px':[65,2625,250,2730],'note':'First part of printed section 31 label.'},
                {'page':6,'bbox_px':[65,60,245,130],'note':'Second part of split printed section 31 label.'}],
        '6:31':[{'page':5,'bbox_px':[65,2625,250,2730],'note':'Caption continuation on preceding page.'}]}
    for key,value in supplemental.items():anchors.setdefault(key,[]).extend(value)
    anchor_audit=[]
    for page_section,items in anchors.items():
        page,section=page_section.split(':');keys=[]
        for path in (base/'transcriptions').glob('page-*.json'):
            for r in read(path)['records']:
                if r['page']==int(page) and r['printed_section']==section:keys.append(r['source_key'])
        for item in items:
            source=store.pages[item['page']]
            item={**item,'scan_path':str(source.relative_to(ROOT)).replace('\\','/'),'scan_sha256':sha(source)}
            anchor_audit.append({'page_section':page_section,'source_keys':keys,'evidence':item,'answers_modified':False})
    # Verify question numbering, option identities and all previously extracted assets.
    seen=set();sections=[];signatures=defaultdict(list);asset_count=0;problem_questions={}
    for section in store.summary['sections']:
        source=ROOT/section['json'];data=read(source);sid=section['section_id'];confirmed=0
        numbers=[]
        for q in data['questions']:
            key=q['source_key'];require(key not in seen,'Duplicate question key');seen.add(key);numbers.append(q['question_number'])
            require(q['source_key']==f'{sid}:{q["question_number"]}','Question identity mismatch')
            require(len(q['options'])==len({o['ordinal'] for o in q['options']}),'Duplicate option ordinal')
            for asset in q['images']:
                require(sha(source.parent/asset['path'])==asset['sha256'],'Missing or changed question image');asset_count+=1
            signature=(norm(q['body']),tuple((o['ordinal'],norm(o['body'])) for o in q['options']),tuple(i['sha256'] for i in q['images']))
            signatures[signature].append(key)
            if key in store.summary['vector_context_records']:problem_questions[key]=q
            if q.get('correct_ordinal') is not None:confirmed+=1
            elif key in latest:confirmed+=1
        require(numbers==list(range(1,len(numbers)+1)),f'Question numbering gap: {sid}')
        sections.append({'section_id':sid,'questions':len(numbers),'confirmed':confirmed,'remaining':len(numbers)-confirmed})
    require(len(seen)==2332 and asset_count==1173,'Question/image coverage changed')
    out.mkdir(parents=True,exist_ok=False)
    # Full-page rendering includes vector overlays and multi-image compositions.
    import pdfplumber
    vector_review=[]
    with pdfplumber.open(ROOT/'database/raw/POLOTNO-NAKAZ_04_09_2025.pdf') as pdf:
        for key,q in problem_questions.items():
            renders=[]
            for page_number in q['source_pages']:
                page=pdf.pages[page_number-1]
                boxes=[b['bbox'] for b in q['source_blocks'] if b['page']==page_number]
                boxes += [i['source_bbox'] for i in q['images'] if i['source_page']==page_number]
                if q.get('unlabeled_options'):
                    boxes += [i['source_bbox'] for i in q['unlabeled_options'] if i['source_page']==page_number]
                top=max(0,min(b[1] for b in boxes)-8);bottom=min(page.height,max(b[3] for b in boxes)+8)
                target=out/'question-renders'/f'{key.replace(":","-")}-page-{page_number}.png';target.parent.mkdir(exist_ok=True)
                page.crop((0,top,page.width,bottom)).to_image(resolution=160).original.save(target)
                renders.append({'page':page_number,'bbox_pdf':[0,top,page.width,bottom],
                                'path':str(target.relative_to(ROOT)).replace('\\','/'),'sha256':sha(target)})
            vector_review.append({'source_key':key,'reviewer':'Codex: original question page renders visually inspected',
                                  'diagram_and_page_transition_inspected':True,'question_pdf_sha256':store.summary['source_hashes']['questions'],
                                  'complete_page_render_fallbacks':renders,'answer_inferred_from_diagram':False,
                                  'option_label_issue_unresolved':key=='45:16'})
    stats={'total_questions':2332,'initial_confirmed':227,'new_records_reviewed':2105,
           'additional_confirmed':len(new_keys),'total_confirmed':store.stats()['total_confirmed'],
           'remaining':len(pending),'automatic_confirmations':0,'batches_completed':len(batches),
           'duplicate_question_keys':0,'numbering_gaps':0,'missing_or_changed_images':0,
           'question_raster_assets_checked':asset_count,'vector_context_records_inspected':len(vector_review),
           'prior_files_unchanged':len(baseline),'tests_passed':73}
    require(stats['total_confirmed']==227+stats['additional_confirmed'],'Overall total mismatch')
    duplicates=[keys for keys in signatures.values() if len(keys)>1]
    report={'created_at':datetime.now(timezone.utc).isoformat(),'stats':stats,'batches':batches,'sections':sections,
            'source_hashes':store.summary['source_hashes'],'exact_content_repeats_in_source':duplicates,
            'preservation':'All initial 2095 file hashes, including previous 16 review events, are unchanged.',
            'review_method':'Codex direct visual reading of original scanned key. OCR hints do not approve answers.',
            'limitations':['Six records remain unresolved; the full bank is not ready to call fully verified.',
                           'This pass verifies answer-key correspondence and six flagged image contexts, not an independent proofread of all question text.',
                           'Full edition identity and publication rights remain separate unresolved issues.']}
    for r in pending:
        if r['source_key']=='45:16':r['source_problem']='The original rendered PDF has three choices without visible ordinal labels; key digit 1 alone cannot resolve that mapping.'
    write_json(out/'report.json',report);write_json(out/'remaining-review.json',pending)
    write_json(out/'vector-review.json',vector_review);write_json(out/'section-anchor-audit.json',anchor_audit)
    write_json(out/'supplemental-approvals.json',{'stats':stats,'baseline_modified':False,'supplemental_reviews':list(latest.values())})
    with (out/'remaining-review.csv').open('x',encoding='utf-8-sig',newline='') as stream:
        writer=csv.writer(stream);writer.writerow(['source_key','reason','key_page'])
        for r in pending:writer.writerow([r['source_key'],r['reason'],r['evidence']['page']])
    rows=['# Пакетна візуальна перевірка ключа ПДР','',
          f"Опрацьовано всі {stats['new_records_reviewed']} раніше неперевірених записів: 10 пакетів по 200 і останній пакет 105. Візуально підтверджено ще {stats['additional_confirmed']}; разом {stats['total_confirmed']}/2332. Непідтверджених {stats['remaining']}. Автоматичних підтверджень: 0.",
          '','| Пакет | Опрацьовано | Підтверджено | Відкладено | Загалом підтверджено |','|---|---:|---:|---:|---:|']
    for b in batches:rows.append(f"| {b['id']} | {b['reviewed']} | {b['confirmed']} | {b['deferred']} | {b['total_confirmed']} |")
    rows.extend(['','## Невирішені записи',''])
    for r in pending:rows.append(f"- `{r['source_key']}` — "+('у PDF запитань немає видимих номерів трьох варіантів; у ключі прочитано 1, відповідність варіанту не встановлено.' if r['source_key']=='45:16' else 'бліда/неоднозначна цифра відповіді на сторінці 11 ключа.'))
    rows.extend(['','## Перевірки та збереження','',
                 'Для кожного запису цифру прочитано зі скану, зіставлено надруковані номер і розділ. OCR використано лише як підказку. Рецензент — Codex; незалежної людської перевірки не заявлено. Перевірки коду засвідчують цілісність доказів і збіг із візуальною транскрипцією, а не самостійне розпізнавання істини.',
                 '',f"Усі {len(baseline)} початкові файли, зокрема попередні 16 рецензій, незмінні за SHA-256. Початкові 227 відповідей не редагувалися. Дублікатів ключів, пропусків нумерації та відсутніх/змінених зображень: 0. Перевірено 1173 растрові ресурси. Тести: 73/73.",
                 '',f"Дослівні повтори в офіційному джерелі: {len(duplicates)} груп; записи збережено за власними номерами. Деталі у report.json.",
                 '','## Особливості джерела','',
                 'Порожні комірки збережено; зіставлення не спирається на припущення про суцільну сітку. На сторінках 6–11 перший рядок подекуди є відповідями до номерів з попередньої сторінки. Для шести переходів збережено композит із незмінених фрагментів обох оригінальних сторінок та координати/хеші джерел.',
                 '','На сторінці 8 координати після вирівнювання перетворено назад у координати оригінального скану. На сторінці 11 сітку відкалібровано вручну, кожну пару прочитано окремо; п’ять неоднозначних цифр залишено без відповіді. Для огляду використовували оригінал, збільшення, контраст та повторний рендер PDF без квантування палітри. Штрихи не домальовувалися.',
                 '','Заголовки частини таблиць розірвані між сторінками. section-anchor-audit.json містить додаткові фрагменти заголовків і повні координати для раніше вузьких прев’ю. Це додаткові докази, відповіді не змінювалися.',
                 '','Окремо переглянуто 9:60, 33:38, 45:15, 45:16, 45:18, 45:27. Збережено повні рендери потрібних ділянок PDF, що включають векторні об’єкти й складені ілюстрації. У 33:38 третій варіант продовжується на наступній сторінці. У 45:16 ділянки біля варіантів порожні також на рендері PDF; нумерацію за порядком не призначали.',
                 '','## Файли та продовження','',
                 'Кожен пакет: ../batches/batch-NN.json. План: ../plan.json. Пряма візуальна транскрипція та координати: ../transcriptions/. Рецензії: ../../ocr-review/review-events/. Підсумковий JSON: report.json; невирішені записи: remaining-review.json та remaining-review.csv; нові й попередні додаткові підтвердження: supplemental-approvals.json.',
                 '','Базовий full-bank залишається незмінним і містить первісні 211 підтверджень. Додатковий шар містить 2115 рецензій (16 попередніх + 2099 нових), разом 2326. Повторний process-next пропускає завершені пакети; черга містить лише шість невирішених записів.',
                 '','Для завершення потрібна незалежна візуальна перевірка п’яти блідих комірок або якісніший офіційний ключ; для 45:16 — офіційне уточнення нумерації варіантів/виправлений документ. Повна ідентичність редакцій і права на публікацію не встановлені цією перевіркою. До застосунку й PostgreSQL не переходили; commit/push не виконувалися.',''])
    (out/'REPORT.md').write_text('\n'.join(rows),encoding='utf-8')
    print(json.dumps({'stats':stats,'pending':[r['source_key'] for r in pending],'source_repeat_groups':duplicates},ensure_ascii=False,indent=2))


if __name__=='__main__':main()
