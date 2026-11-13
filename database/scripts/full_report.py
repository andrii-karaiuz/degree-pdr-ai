"""Assemble complete bank inventory, conservative answer status, and review queue."""
from pathlib import Path
from collections import Counter
from datetime import datetime,timezone
import argparse,csv,json,re
from import_official import ROOT,local_path,norm,sha,write_json


def approval_matches(record, sid, number, ordinals, structural_reasons):
    return bool(record and record.get('confirmed') is True and record.get('section_id')==sid
                and record.get('printed_question_number')==number
                and type(record.get('correct_ordinal')) is int and record['correct_ordinal'] in ordinals
                and not structural_reasons)


def main():
    import pypdfium2 as pdfium
    from PIL import Image
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--work',required=True)
    args=parser.parse_args();base=local_path(args.work)
    index=json.loads((base/'section-index.json').read_text(encoding='utf-8'))
    cache={int(p.stem):json.loads(p.read_text(encoding='utf-8')) for p in (base/'pages').glob('[0-9]*.json')}
    qsource=json.loads((base/'pages/source.json').read_text(encoding='utf-8'))
    asource=json.loads((base/'key/source.json').read_text(encoding='utf-8'))
    approvals=json.loads((base/'visual-approvals.json').read_text(encoding='utf-8'))
    structure=json.loads((base/'structure-reviews.json').read_text(encoding='utf-8'))
    hashes={'questions':sha(Path(qsource['path'])),'answers':sha(Path(asource['path']))}
    if hashes!=approvals['source_hashes']:raise ValueError('Approvals refer to other source files')
    lookup={};fragments_by_section={};key_diagnostics=[];key_pages=[]
    for path in sorted((base/'key').glob('page-*.json')):
        data=json.loads(path.read_text(encoding='utf-8'));key_pages.append(data['page'])
        key_diagnostics += data['diagnostics']
        for f in data['fragments']:
            sid=f.get('section_id_candidate')
            if sid:fragments_by_section.setdefault(sid,[]).append(f)
            if not sid:continue
            for row in f['rows']:
                for cell in row:
                    n=cell['question']['value'];answer=cell['answer']['value']
                    if n is not None:
                        lookup.setdefault(f'{sid}:{n}',[]).append({'correct_ordinal_candidate':answer,
                            'source_page':f['page'],'fragment_id':f['fragment_id'],'scan_path':f['page_image'],
                            'scan_sha256':f['page_sha256'],'question_bbox_px':cell['question_bbox_px'],
                            'answer_bbox_px':cell['answer_bbox_px'],'question_ocr':cell['question'],
                            'answer_ocr':cell['answer'],'fragment_issues':f['issues'],
                            'label_reads':f['label_reads'],'alignment':f.get('alignment')})
    preserved=[]
    before=json.loads((base/'preserved-before.json').read_text(encoding='utf-8'))
    for folder,files in before.items():
        root=ROOT/'database/generated'/folder
        after={str(p.relative_to(root)):sha(p) for p in root.rglob('*') if p.is_file()}
        preserved.append({'folder':folder,'files':len(files),'unchanged':files==after,
                          'changed':[name for name,value in files.items() if after.get(name)!=value],
                          'added':sorted(after.keys()-files.keys())})
    if not all(p['unchanged'] for p in preserved):raise ValueError('Verified sections changed')
    write_json(base/'preservation-check.json',preserved)
    summary=[];queue=[];all_records=[];checks=[];media_seen=[];vector_records=[]
    pdf=pdfium.PdfDocument(qsource['path'])
    for unit in index['sections']:
        sid=unit['section_id'];old=sid in {'1','2','3','4','5','6'}
        if old:
            folder=ROOT/'database/generated'/('section-1' if sid=='1' else f'sections-2-3/verified/section-{sid}' if sid in {'2','3'} else f'sections-4-6/verified/section-{sid}')
            path=folder/('section-1.json' if sid=='1' else 'questions.json')
            data=json.loads(path.read_text(encoding='utf-8'));questions=data['questions']
            errors=[];warnings=data.get('validation',{}).get('warnings',[])
        else:
            folder=base/'sections-refined'/f'section-{sid}'
            if not (folder/'extracted.json').exists():folder=base/'sections'/f'section-{sid}'
            data=json.loads((folder/'extracted.json').read_text(encoding='utf-8'));questions=data['questions'];errors=list(data['issues']);warnings=[]
            for qi,q in enumerate(questions):
                q['review_reasons']=sorted(set(q['review_reasons']))
                if q['source_key'] in structure:
                    patch=structure[q['source_key']];q['body']=patch['body'];q['unlabeled_options']=patch['unlabeled_options']
                    q['review_reasons']=[r for r in q['review_reasons'] if r!='invalid_option_numbering_or_count']+['unlabeled_options_in_source']
                structural_reasons=list(q['review_reasons'])
                # Preserve composite graphics as page evidence, without inventing
                # semantic image boundaries or double-counting them as PDF images.
                if 'vector_graphics_need_visual_review' in q['review_reasons']:
                    q['page_visual_evidence']=[]
                    end=questions[qi+1]['start'] if qi+1<len(questions) else unit['end_exclusive']
                    for page in q['source_pages']:
                        p=pdf[page-1];bitmap=p.render(scale=150/72);im=bitmap.to_pil().copy();bitmap.close();p.close()
                        top=q['start']['top'] if page==q['start']['page'] else 0
                        bottom=end['top'] if page==end['page'] else cache[page]['height']
                        scale=im.height/cache[page]['height'];bbox=(0,round(top*scale),im.width,round(bottom*scale))
                        target=folder/'visual-evidence'/f'{sid}-{q["question_number"]}-page-{page}.png';target.parent.mkdir(exist_ok=True)
                        im.crop(bbox).save(target);im.close()
                        q['page_visual_evidence'].append({'path':str(target.relative_to(folder)).replace('\\','/'),
                                                         'sha256':sha(target),'source_page':page,'source_y_range':[top,bottom]})
                    vector_records.append(q['source_key'])
                candidates=lookup.get(q['source_key'],[])
                q['key_candidates']=candidates
                q['correct_ordinal']=None;q['correct_answer']=None;q['answer_status']='needs_visual_verification'
                if not fragments_by_section.get(sid):q['review_reasons'].append('key_section_label_or_grid_unresolved')
                elif not candidates:q['review_reasons'].append('key_question_number_not_reliably_read')
                elif len(candidates)>1:q['review_reasons'].append('ambiguous_or_duplicate_key_candidates')
                else:
                    c=candidates[0]
                    if c['correct_ordinal_candidate'] is None:q['review_reasons'].append('key_answer_not_reliably_read')
                    elif c['correct_ordinal_candidate'] not in [o['ordinal'] for o in q['options']]:q['review_reasons'].append('ocr_candidate_outside_option_range')
                    else:q['review_reasons'].append('ocr_candidate_not_visually_verified')
                approved=approvals['records'].get(q['source_key'])
                if not data['issues'] and approval_matches(approved,sid,q['question_number'],[o['ordinal'] for o in q['options']],structural_reasons):
                    evidence=(base/approved['scan_path']).resolve()
                    ordinal=approved['correct_ordinal']
                    if approved['confirmed'] and ordinal in [o['ordinal'] for o in q['options']] and evidence.is_file() and sha(evidence)==approved['scan_sha256']:
                        q['correct_ordinal']=ordinal;q['correct_answer']=next(o['body'] for o in q['options'] if o['ordinal']==ordinal)
                        q['answer_status']='confirmed_visual_scan';q['answer_evidence']={**approved,'reviewer':approvals['reviewer'],'reviewed_at':approvals['reviewed_at']}
                        q['review_reasons']=[]
                q['review_reasons']=sorted(set(q['review_reasons']))
                q['needs_manual_review']=q['correct_ordinal'] is None or bool(q['review_reasons'])
                for im in q['images']:
                    path=folder/im['path']
                    if not path.is_file() or sha(path)!=im['sha256']:errors.append({'code':'image_missing_or_changed','key':q['source_key']})
                    else:
                        with Image.open(path) as png:png.verify()
                    media_seen.append((im['source_page'],im['source_image_index']))
                original=' '.join(b['text'] for b in q['source_blocks'])
                texts=[q['body']]+[o['body'] for o in q['options']]+[o['body'] for o in q.get('unlabeled_options',[])]
                if any(norm(t) not in norm(original) for t in texts):errors.append({'code':'text_assembly','key':q['source_key']})
                for block in q['source_blocks']:
                    if not any(l['text']==block['text'] and abs(l['top']-block['bbox'][1])<.001 for l in cache[block['page']]['lines']):errors.append({'code':'block_not_in_pdf','key':q['source_key']})
                structural=[r for r in q['review_reasons'] if r in ['unlabeled_options_in_source','invalid_option_numbering_or_count','empty_text','text_assembly_not_in_source']]
                for reason in structural:errors.append({'code':reason,'key':q['source_key']})
                if 'duplicate_full_record' in q['review_reasons']:warnings.append({'code':'duplicate_in_source','key':q['source_key']})
            data.update({'questions':questions,'source_hashes':hashes,'confirmation_policy':'Only externally visually verified scan answers are confirmed; OCR never approves itself'})
            path=folder/'questions.json';write_json(path,data)
        ids=[q.get('question_number',q.get('number')) for q in questions]
        numbered_options=sum(len(q['options']) for q in questions)
        row={'section_id':sid,'title':unit['title'],'start':unit['start'],'end_exclusive':unit['end_exclusive'],
             'question_count':len(questions),'numbered_option_count':numbered_options,
             'unlabeled_option_text_count':sum(len(q.get('unlabeled_options',[])) for q in questions),
             'questions_with_images':sum(bool(q['images']) for q in questions),'image_count':sum(len(q['images']) for q in questions),
             'confirmed_answers':sum(q.get('correct_ordinal') is not None for q in questions),
             'records_needing_review':sum(q.get('correct_ordinal') is None or bool(q.get('review_reasons',[])) for q in questions),
             'ocr_candidate_records':sum(any(c['correct_ordinal_candidate'] in [o['ordinal'] for o in q['options']] for c in q.get('key_candidates',[])) for q in questions),
             'errors':errors,'warning_count':len(warnings),'warnings':warnings,
             'numbering_missing':sorted(set(range(1,max(ids,default=0)+1))-set(ids)),
             'numbering_duplicates':[n for n,c in Counter(ids).items() if c>1],
             'json':str(path.relative_to(ROOT)).replace('\\','/'),'preserved_previous_result':old}
        if not old:write_json(folder/'validation.json',row)
        summary.append(row)
        for q in questions:
            all_records.append((sid,q))
            if q.get('correct_ordinal') is None or bool(q.get('review_reasons',[])):
                queue.append({'source_key':q['source_key'],'section_id':sid,'question_number':q.get('question_number',q.get('number')),
                              'source_pages':q['source_pages'],'reasons':q.get('review_reasons',[]),
                              'candidate_count':len(q.get('key_candidates',[])),'json':row['json']})
    pdf.close()
    # Whole-bank image conservation. Previous six sections are kept byte-for-byte.
    previous_images=sum(r['image_count'] for r in summary if r['preserved_previous_result'])
    all_pdf_images=sum(len(p['images']) for p in cache.values())
    checks += [{'name':'Every PDF raster object accounted for','passed':len(media_seen)+previous_images==all_pdf_images},
               {'name':'Remaining raster objects assigned once','passed':len(media_seen)==len(set(media_seen))},
               {'name':'65 units, 63 top-level sections','passed':len(summary)==65 and index['top_level_sections']==63},
               {'name':'All 11 key pages attempted and checkpointed','passed':key_pages==list(range(1,12))},
               {'name':'Previous six sections preserved','passed':all(p['unchanged'] for p in preserved)},
               {'name':'No question-number gaps or duplicates','passed':not any(r['numbering_missing'] or r['numbering_duplicates'] for r in summary)}]
    totals={k:sum(r[k] for r in summary) for k in ['question_count','numbered_option_count','unlabeled_option_text_count','questions_with_images','image_count','confirmed_answers','records_needing_review','ocr_candidate_records']}
    totals['structural_errors']=sum(len(r['errors']) for r in summary);totals['warning_count']=sum(r['warning_count'] for r in summary)
    report={'created_at':datetime.now(timezone.utc).isoformat(),'source_hashes':hashes,'units':65,'top_level_sections':63,
            'sections':summary,'totals':totals,'checks':checks,'preservation':preserved,
            'key_sections_with_ocr_label_candidates':sorted(fragments_by_section),
            'key_sections_not_reliably_indexed':sorted({r['section_id'] for r in summary}-fragments_by_section.keys()),
            'key_page_diagnostics':key_diagnostics,'vector_context_records':vector_records,
            'compatibility_status':'No confirmed edition mismatch; complete key compatibility remains unverified where OCR is unresolved.',
            'policy':'OCR candidates are never counted as confirmed answers.'}
    write_json(base/'report.json',report);write_json(base/'manual-review.json',queue)
    with (base/'manual-review.csv').open('x',encoding='utf-8-sig',newline='') as stream:
        writer=csv.DictWriter(stream,fieldnames=['source_key','section_id','question_number','source_pages','reasons','candidate_count','json']);writer.writeheader();writer.writerows(queue)
    with (base/'statistics.csv').open('x',encoding='utf-8-sig',newline='') as stream:
        fields=['section_id','question_count','questions_with_images','image_count','confirmed_answers','records_needing_review','ocr_candidate_records','error_count','start_page','end_page']
        writer=csv.DictWriter(stream,fieldnames=fields);writer.writeheader()
        for r in summary:writer.writerow({**{k:r[k] for k in fields if k in r},'error_count':len(r['errors']),'start_page':r['start']['page'],'end_page':r['end_exclusive']['page']})
    lines=['# Повний банк: пакетне витягування','',f'Основних розділів: 63. Окремих блоків нумерації: 65. Сторінок PDF: 539.','',
           '| Розділ | Запитань | Із зображеннями | Растрових фрагментів | Відповідей підтверджено | Потребує перевірки | Помилок структури |',
           '|---|---:|---:|---:|---:|---:|---:|']
    for r in summary:lines.append(f'| {r["section_id"]} | {r["question_count"]} | {r["questions_with_images"]} | {r["image_count"]} | {r["confirmed_answers"]} | {r["records_needing_review"]} | {len(r["errors"])} |')
    lines += ['',f'Разом: {totals}.','',
              'OCR-кандидати не затверджені. Нові підтвердження лише для 7 та 8.2 за збереженою візуальною рецензією скану.',
              'Повна сумісність ключа ще не доведена: нерозбірливі заголовки, неповні сітки та слабкі цифри збережені в діагностиці.',
              'Структурна проблема: 45:16 має три тексти варіантів без достовірних номерів; ordinal=null, номер не відновлюється здогадкою.',
              'Повтори у джерелі: 35:34/35:146 та 37:19/37:34. Записи збережено, не видалено.',
              'Для 6 запитань із векторними накладками збережено знімки всього графічного контексту; потрібна візуальна перевірка.',
              'Растрові фрагменти — об’єкти PDF, зокрема дрібні накладки; це не автоматично визначена кількість семантичних ілюстрацій.',
              '', '[Перелік ручної перевірки JSON](manual-review.json), [CSV](manual-review.csv), [статистика CSV](statistics.csv), [межі всіх розділів](section-index.json).',
              'Оригінали, проміжні витяги та результати поза Git. PostgreSQL, commit та push не виконувалися.']
    with (base/'REPORT.md').open('x',encoding='utf-8') as stream:stream.write('\n'.join(lines))
    print(json.dumps({'totals':totals,'checks':checks,'key_label_units':len(fragments_by_section)},ensure_ascii=False,indent=2))


if __name__=='__main__':main()
