"""Export independent automatic/visual statuses and current conservative readiness."""
import argparse,json,re
from collections import Counter
from bank_adapter import COMPONENTS,Context
from content_review import ContentStore,VISUAL_PARTS,visual_state
from import_official import ROOT,local_path,sha,write_json


def source_coverage(store):
    import pypdfium2 as pdfium
    ctx=Context();bad=[];linked=Counter();original=Counter()
    for key,row in store.records.items():
        q=row['record'];raw=next(r for r in ctx.load(q['source_json'],q['source_json_sha256'])['questions'] if r['source_key']==key)
        line=row['independent_line_checks'][0];text=line.get('fresh',raw['source_blocks'][0]['text'])
        number=re.match(r'^\s*(\d+)\.',text)
        if not number or int(number[1])!=q['question_number']:bad.append(key)
        for im in q['images']:linked[(im['source_page'],tuple(round(x,2) for x in im['source_bbox']))]+=1
    pdf=pdfium.PdfDocument(store.pdf_path)
    try:
        for n in range(len(pdf)):
            page=pdf[n];h=page.get_height()
            for obj in page.get_objects():
                if obj.type==3:
                    l,b,r,t=obj.get_bounds();original[(n+1,tuple(round(x,2) for x in [l,h-t,r,h-b]))]+=1
            page.close()
    finally:pdf.close()
    def locations(counter):return [{'page':p,'bbox':list(b),'count':n} for (p,b),n in counter.items()]
    return {'question_number_prefix_matches':len(store.records)-len(bad),'question_number_prefix_mismatches':bad,
            'pdf_raster_objects':sum(original.values()),'stored_raster_links':sum(linked.values()),
            'unrepresented_pdf_images':locations(original-linked),'linked_images_without_pdf_object':locations(linked-original)}


def export(work,out):
    work=local_path(work);out=local_path(out);out.mkdir(parents=True,exist_ok=False)
    store=ContentStore(work);latest=store.latest();audit=json.loads((work/'report.json').read_text(encoding='utf-8'))
    statuses=[];counts={p:Counter() for p in COMPONENTS};pending=[]
    for key,row in store.records.items():
        parts={}
        for p in COMPONENTS:
            event=latest.get((key,p));visual=visual_state(row,p,event)
            parts[p]={**row['verification'][p],'visual':visual,'event_id':event['id'] if event else None}
            counts[p][visual]+=1
        content_ok=all(parts[p]['visual'] in {'verified','inherited_verified'} for p in VISUAL_PARTS)
        ready=content_ok and row['record']['status']=='confirmed' and not any(c['automatic']=='failed' for c in parts.values())
        result={'source_key':key,'verification':parts,'answer_provenance':row['record']['status'],
                'ready_for_use':ready,'baseline_ready_for_use':row['baseline_ready_for_use']}
        statuses.append(result)
        if not ready:pending.append({'source_key':key,'components':[p for p in VISUAL_PARTS if parts[p]['visual'] not in {'verified','inherited_verified'}],
                                     'answer_provenance':row['record']['status']})
    sample=json.loads((work/'representative-sample.json').read_text(encoding='utf-8'))['records']
    inspected={e['source_key'] for e in latest.values()}
    sample_complete=[r['source_key'] for r in sample if all((r['source_key'],p) in latest or store.records[r['source_key']]['verification'][p]['visual']=='inherited_verified' for p in ['text','options','images'])]
    explicit=[e for e in latest.values() if e['decision']=='needs_review']
    remaining=[r for r in store.records.values() if not r['baseline_ready_for_use']]
    report={'total_records':len(statuses),'automatic_all_passed':audit['automatic_all_passed'],'automatic_flagged':audit['automatic_needs_review'],
            'of_remaining_2253':{'automatic_passed':sum(not r['issues'] for r in remaining),'automatic_flagged':sum(bool(r['issues']) for r in remaining)},
            'independently_read_from_pdf_automatically':len(statuses),
            'new_visual_sample_records_inspected':len(inspected),'previously_unreviewed_records_visually_inspected':sum(not store.records[k]['baseline_ready_for_use'] for k in inspected),
            'visual_sample_sections':len({store.records[k]['record']['topic_code'] for k in inspected}),
            'sample_records_with_all_three_content_components_examined':len(sample_complete),
            'sample_records_with_all_three_content_components_approved':sum(all(visual_state(store.records[k],p,latest.get((k,p))) in {'verified','inherited_verified'} for p in ['text','options','images']) for k in inspected),
            'visual_problem_records':sorted({e['source_key'] for e in explicit}),'visual_problem_components':len(explicit),
            'baseline_full_approvals_preserved_in_original_bank':audit['baseline_fully_ready'],
            'baseline_records_requiring_recheck_after_documented_visual_issue':sorted({e['source_key'] for e in explicit if store.records[e['source_key']]['baseline_ready_for_use']}),
            'current_conservative_fully_ready':sum(r['ready_for_use'] for r in statuses),'records_requiring_manual_review_of_some_component':len(pending),
            'component_visual_counts':{p:dict(v) for p,v in counts.items()},'new_component_approvals':store.summary()['new_visual_component_approvals'],
            'images':{k:audit[k] for k in ['source_image_links','exact_image_pixel_matches']},
            'structural_error_records':audit['records_with_errors'],'categories_assigned':0,
            'full_active_bank_import_ready':False,'canonical_bank_modified':False,'answers_modified':False,
            'postgreSQL_accessed':False,'commit_performed':False,'push_performed':False,
            'fresh_source_coverage':source_coverage(store),
            'limitations':['Purposive sample, not a random accuracy estimate or a visual verification of the entire bank.',
                          'Automatic checks never create visual approvals. Category evidence candidates are not assigned driver categories.',
                          'Previous bank/import bundle remain immutable snapshots. This newer audit overlay records a documented recheck for 1:44; do not activate the older bundle as if that issue were resolved.',
                          'External answer confirmations for 53:39 and 54:24 remain external; their 2025 official-key reading is still unresolved.']}
    write_json(out/'report.json',report);write_json(out/'verification-statuses.json',{'records':statuses})
    write_json(out/'manual-review-queue.json',{'records':pending})
    write_json(out/'visual-findings.json',{'events':explicit})
    write_json(out/'automatic-findings.json',json.loads((work/'problem-records.json').read_text(encoding='utf-8')))
    headings=[]
    for p in sorted((work/'sections').glob('*.json')):
        section=json.loads(p.read_text(encoding='utf-8'))
        headings.append({'section_id':section['section_id'],'independent_heading_match':section['heading_pdf_match'],
                         'source_heading_text':section['heading_text'],'explicit_heading_category_candidates':section['records'][0]['heading_category_candidates'],
                         'question_category_assignment_created':False})
    write_json(out/'section-category-evidence.json',{'sections':headings})
    print(json.dumps(report,ensure_ascii=True,indent=2))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--work',default='content-quality-v2');p.add_argument('--out',required=True)
    a=p.parse_args();export(a.work,a.out)
