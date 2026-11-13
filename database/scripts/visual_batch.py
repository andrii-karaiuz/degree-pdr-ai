"""Resumable 200-record visual review batches; no OCR can approve a record.

Transcriptions must be supplied by a reviewer who actually inspected the source.
Pixel grids locate evidence only. Numbers/answers come from explicit transcription.
"""
import argparse,json,sys
from datetime import datetime,timezone
from pathlib import Path
from import_official import ROOT,local_path,sha,write_json
from review_tool import ReviewStore


def read(path):return json.loads(path.read_text(encoding='utf-8'))


def grid(page,base,offset=0,deskew=False):
    import cv2,numpy as np
    from batch_official import peaks
    path=ROOT/f'database/generated/full-bank/key/page-{page:02}.png'
    raw=cv2.imread(str(path));inverse=None
    if deskew:
        alignment=read(ROOT/f'database/generated/full-bank/key/page-{page:02}.json')['alignment']
        require(alignment is not None,'No recorded alignment for this page')
        matrix=np.array(alignment['matrix_original_to_processed'])
        raw=cv2.warpAffine(raw,matrix,(raw.shape[1],raw.shape[0]),borderValue=(255,255,255))
        inverse=cv2.invertAffineTransform(matrix).tolist()
    gray=cv2.cvtColor(raw,cv2.COLOR_BGR2GRAY)
    binary=cv2.threshold(gray,200,255,cv2.THRESH_BINARY_INV)[1]
    horizontal=cv2.morphologyEx(binary,cv2.MORPH_OPEN,cv2.getStructuringElement(cv2.MORPH_RECT,(100,1)))
    yy=peaks(np.count_nonzero(horizontal[:,400:1280],axis=1),200)[offset:]
    vertical=cv2.morphologyEx(binary,cv2.MORPH_OPEN,cv2.getStructuringElement(cv2.MORPH_RECT,(1,35)))
    rows=[]
    for ri in range(0,len(yy)-2,2):
        top,middle,bottom=yy[ri:ri+3]
        xs=peaks(np.count_nonzero(vertical[top:bottom],axis=0),(bottom-top)*.35,gap=5)
        rows.append({'row_index':ri//2,'y':[top,middle,bottom],'columns':xs})
    result={'page':page,'scan_sha256':sha(path),'rows':rows,'line_count':len(yy),'visually_selected_line_offset':offset,'matrix_processed_to_original':inverse,'role':'Evidence coordinates only; not number/answer recognition'}
    write_json(base/f'grid-{page:02}.json',result)
    return result


def original_box(grid,box):
    if not grid.get('matrix_processed_to_original'):return box
    import numpy as np
    a,b,c,d=box;points=np.array([[a,b,1],[c,b,1],[a,d,1],[c,d,1]])
    mapped=points@np.array(grid['matrix_processed_to_original']).T
    return [float(mapped[:,0].min()),float(mapped[:,1].min()),float(mapped[:,0].max()),float(mapped[:,1].max())]


def record(base,page,row_index,section,tokens,label_box):
    source=read(base/f'grid-{page:02}.json');row=source['rows'][row_index]
    require(len(row['columns'])==11,f'Grid row {page}/{row_index} has {len(row["columns"])} columns')
    require(len(tokens)==8,'Provide eight explicit cells, using - for a visually empty cell')
    top,middle,bottom=row['y'];xs=row['columns'];records=[]
    for col,token in enumerate(tokens):
        if token=='-':continue
        number,answer=token.split('=');n=int(number);a=None if answer=='?' else int(answer)
        records.append({'source_key':f'{section}:{n}','correct_ordinal':a,'printed_section':section,'printed_number':n,
                        'page':page,'row_index':row_index,'column':col,'scan_sha256':source['scan_sha256'],
                        'selection':{'page':page,'label_bbox_px':label_box,
                                     'question_bbox_px':original_box(source,[xs[col+2]+5,top+6,xs[col+3]-5,middle-5]),
                                     'answer_bbox_px':original_box(source,[xs[col+2]+5,middle+5,xs[col+3]-5,bottom-5])},
                        'reviewer':'Codex: direct visual reading of original scan; OCR is not approval',
                        'reason':None if a is not None else 'digit_not_unambiguously_legible_on_original_scan'})
    target=base/'transcriptions'/f'page-{page:02}-row-{row_index:02}.json'
    write_json(target,{'page':page,'row_index':row_index,'source_scan':f'database/generated/full-bank/key/page-{page:02}.png',
                       'source_sha256':source['scan_sha256'],'created_at':datetime.now(timezone.utc).isoformat(),'records':records})


def record_cross(base,section,tokens,question_page,question_y,answer_page,answer_y,label_page,label_box):
    qgrid=read(base/f'grid-{question_page:02}.json');agrid=read(base/f'grid-{answer_page:02}.json')
    qxs=qgrid['rows'][-1]['columns'];axs=agrid['rows'][0]['columns'];records=[]
    require(len(qxs)==len(axs)==11 and len(tokens)==8,'Cross-page grid unresolved')
    for col,token in enumerate(tokens):
        if token=='-':continue
        number,answer=token.split('=');n=int(number);a=None if answer=='?' else int(answer)
        selection={'cross_page_pair':{
            'label':{'page':label_page,'bbox_px':label_box},
            'question':{'page':question_page,'bbox_px':original_box(qgrid,[qxs[col+2]+5,question_y[0],qxs[col+3]-5,question_y[1]])},
            'answer':{'page':answer_page,'bbox_px':original_box(agrid,[axs[col+2]+5,answer_y[0],axs[col+3]-5,answer_y[1]])}}}
        records.append({'source_key':f'{section}:{n}','correct_ordinal':a,'printed_section':section,'printed_number':n,
                        'page':answer_page,'selection':selection,'reviewer':'Codex: direct visual comparison of adjacent original PDF pages',
                        'reason':None if a is not None else 'digit_not_unambiguously_legible_on_original_scan'})
    source=f'database/generated/full-bank/key/page-{answer_page:02}.png'
    write_json(base/'transcriptions'/f'cross-{section}-{tokens[0].split("=")[0]}.json',
               {'page':answer_page,'source_scan':source,'source_sha256':sha(ROOT/source),'records':records})


def require(condition,message):
    if not condition:raise ValueError(message)


def init(base,store):
    require(not (base/'plan.json').exists(),'Review plan already exists; use process-next to resume')
    latest=store.latest();pending=[k for k in store.records if k not in latest]
    if not (base/'baseline.json').exists():
        snapshot={}
        for root in [local_path('full-bank'),local_path('section-1'),local_path('sections-2-3/verified'),
                     local_path('sections-4-6/verified'),local_path('ocr-review')/'review-events']:
            for path in root.rglob('*'):
                if path.is_file():snapshot[str(path.relative_to(ROOT)).replace('\\','/')]=sha(path)
        write_json(base/'baseline.json',snapshot)
    plan={'initial_stats':store.stats(),'batch_size':200,'pending':len(pending),
          'batches':[{'id':i//200+1,'keys':pending[i:i+200]} for i in range(0,len(pending),200)]}
    write_json(base/'plan.json',plan)


def process(base,store):
    plan=read(base/'plan.json');transcriptions={}
    for path in sorted((base/'transcriptions').glob('*.json')):
        d=read(path)
        require(sha(ROOT/d['source_scan'])==d['source_sha256'],'Original scan changed')
        for r in d['records']:
            require(r['source_key'] not in transcriptions,f'Duplicate transcription: {r["source_key"]}')
            transcriptions[r['source_key']]=r
    anchors=read(base/'section-anchors.json') if (base/'section-anchors.json').exists() else {}
    for batch in plan['batches']:
        path=base/'batches'/f'batch-{batch["id"]:02}.json'
        if path.exists():continue
        missing=[k for k in batch['keys'] if k not in transcriptions]
        require(not missing,f'Batch {batch["id"]} has unreviewed records: {missing[:10]} ({len(missing)} total)')
        before=store.stats();results=[];latest=store.latest()
        for key in batch['keys']:
            r=transcriptions[key];q=store.records[key]
            require(r['printed_section']==q['section_id'] and r['printed_number']==q['question_number'],'Printed identity mismatch')
            if key in latest:
                require(latest[key]['correct_ordinal']==r['correct_ordinal'],'Existing approval conflict; do not overwrite')
                results.append({'source_key':key,'status':'confirmed','event_id':latest[key]['id'],'resumed':True});continue
            if r['correct_ordinal'] is None:
                results.append({'source_key':key,'status':'deferred','reason':r['reason'],'evidence':r});continue
            try:
                e=store.confirm({'source_key':key,'correct_ordinal':r['correct_ordinal'],**r['selection'],
                                 'identity_checked':True,'answer_read_from_scan':True,'reviewer':r['reviewer'],
                                 'additional_visual_evidence':anchors.get(f'{r["page"]}:{r["printed_section"]}',[])})
                results.append({'source_key':key,'status':'confirmed','event_id':e['id']})
            except ValueError as error:
                results.append({'source_key':key,'status':'deferred','reason':str(error),'evidence':r})
        after=store.stats();latest=store.latest()
        for result in results:
            if result['status']=='confirmed':
                e=latest[result['source_key']];r=transcriptions[result['source_key']]
                require(e['correct_ordinal']==r['correct_ordinal'] and e['evidence']['source_page']==r['page'],'Saved answer differs from visual transcription')
                require(sha(ROOT/e['scan_path'])==e['scan_sha256'],'Saved scan evidence changed')
        write_json(path,{'id':batch['id'],'planned':len(batch['keys']),'before':before,'after':after,
                         'confirmed':sum(r['status']=='confirmed' for r in results),'deferred':sum(r['status']=='deferred' for r in results),
                         'newly_saved':sum(r['status']=='confirmed' and not r.get('resumed') for r in results),
                         'resumed_existing_events':sum(bool(r.get('resumed')) for r in results),
                         'checks':{'unique_keys':len(set(batch['keys']))==len(batch['keys']),
                                   'all_planned_records_accounted':len(results)==len(batch['keys']),
                                   'saved_answers_match_direct_scan_transcriptions':True,'source_evidence_hashes_valid':True},
                         'results':results,'completed_at':datetime.now(timezone.utc).isoformat()})
        print(json.dumps({'batch':batch['id'],'planned':len(results),'confirmed':sum(r['status']=='confirmed' for r in results),'stats':after}));return
    print('All planned batches are complete')


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--work',default='visual-batches')
    sub=parser.add_subparsers(dest='command',required=True)
    sub.add_parser('init');p=sub.add_parser('grid');p.add_argument('page',type=int);p.add_argument('--offset',type=int,choices=[0,1],default=0);p.add_argument('--deskew',action='store_true')
    p=sub.add_parser('record');p.add_argument('page',type=int);p.add_argument('row',type=int);p.add_argument('section');p.add_argument('cells',nargs=8)
    p.add_argument('--label',nargs=4,type=float,required=True)
    sub.add_parser('process-next')
    args=parser.parse_args();base=local_path(args.work);base.mkdir(exist_ok=True)
    if args.command=='grid':print(json.dumps(grid(args.page,base,args.offset,args.deskew)))
    elif args.command=='record':record(base,args.page,args.row,args.section,args.cells,args.label)
    else:
        store=ReviewStore(local_path('ocr-review'),local_path('full-bank'))
        if args.command=='init':init(base,store)
        else:process(base,store)


if __name__=='__main__':main()
