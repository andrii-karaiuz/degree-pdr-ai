"""Compare OCR engines on immutable, previously visually confirmed scan cells."""
from pathlib import Path
from collections import Counter
import argparse,csv,json,re,subprocess,time
from import_official import ROOT,local_path,sha,write_json
from batch_official import recognize_cell


def controls(base):
    full=ROOT/'database/generated/full-bank'
    report=json.loads((full/'report.json').read_text(encoding='utf-8'))
    truth={}
    for s in report['sections']:
        d=json.loads((ROOT/s['json']).read_text(encoding='utf-8'))
        for q in d['questions']:
            if q.get('correct_ordinal') is not None:truth[q['source_key']]=q['correct_ordinal']
    result=[]
    def add(sid,n,cell,page,origin):
        key=f'{sid}:{n}'
        result.append({'source_key':key,'section_id':str(sid),'question_number':n,'answer':truth[key],
                       'source_page':page,'image':str((full/f'key/page-{page:02}.png').resolve()),
                       'image_sha256':sha(full/f'key/page-{page:02}.png'),
                       'question_bbox_px':cell['question_bbox_px'],'answer_bbox_px':cell['answer_bbox_px'],
                       'provenance':origin,'split':'development' if str(sid) in {'1','2','3'} else 'holdout'})
    # The single empty slot after printed question 21 is visually verified.
    layout=json.loads((base/'control-layout.json').read_text(encoding='utf-8'))
    first=json.loads((ROOT/'database/generated/section-1/key-review.json').read_text(encoding='utf-8'))
    page1=json.loads((full/'key/page-01.json').read_text(encoding='utf-8'))['fragments'][0]
    for ri,row in enumerate(first['rows']):
        for n,answer in zip(row['question_numbers'],row['correct_ordinals'],strict=True):
            if truth[f'1:{n}']!=answer:raise ValueError('Section 1 provenance disagrees with bank')
        for n,col in zip(row['question_numbers'],layout['section1_columns'][ri],strict=True):
            add('1',n,page1['rows'][ri][col],1,'section-1/key-review.json; visually checked blank slot')
    for source in ['sections-2-3/verified-key.json','sections-4-6/verified-key.json']:
        data=json.loads((ROOT/'database/generated'/source).read_text(encoding='utf-8'))
        for sid,records in data['sections'].items():
            for n,record in records.items():
                if truth[f'{sid}:{n}']!=record['correct_ordinal']:raise ValueError('Existing approvals disagree')
                add(sid,int(n),record,record['source_page'],source)
    page2=json.loads((full/'key/page-02.json').read_text(encoding='utf-8'))['fragments']
    approvals=json.loads((full/'visual-approvals.json').read_text(encoding='utf-8'))
    for key,record in approvals['records'].items():
        if not record['confirmed'] or truth[key]!=record['correct_ordinal']:
            raise ValueError('Supplemental provenance disagrees with bank')
        if sha(full/record['scan_path'])!=record['scan_sha256']:
            raise ValueError('Previous visual evidence changed')
    for sid,spec in layout['extra_sections'].items():
        fragment=next(f for f in page2 if f['fragment_id']==spec['fragment_id'])
        for n,col in enumerate(spec['columns'],1):add(sid,n,fragment['rows'][0][col],2,'full-bank/visual-approvals.json')
    if {r['source_key'] for r in result}!=set(truth) or len(result)!=211:raise ValueError('Control coverage mismatch')
    write_json(base/'controls.json',result)
    audit={'confirmed_total':len(truth),'sections_1_to_6':sum(s.split(':')[0] in {'1','2','3','4','5','6'} for s in truth),
           'additional_7':sum(s.startswith('7:') for s in truth),'additional_8_2':sum(s.startswith('8.2:') for s in truth),
           'source_hash':sha(ROOT/'database/raw/Numer_-vidpovidej-do-nakazu.pdf'),
           'control_keys_unique':len({r['source_key'] for r in result})==len(result),
           'paired_column_coordinates_valid':all(abs(sum(r['question_bbox_px'][::2])-sum(r['answer_bbox_px'][::2]))<=2 and r['question_bbox_px'][3]<r['answer_bbox_px'][1] for r in result),
           'section1_blank_slot_columns':layout['section1_columns'][2],
           'split_counts':dict(Counter(r['split'] for r in result))}
    write_json(base/'provenance-audit.json',audit)
    return result


def metrics(records):
    result=[]
    for split in ['development','holdout','all']:
        group=[r for r in records if split=='all' or r['split']==split]
        accepted=[r for r in group if r['number_value'] is not None and r['answer_value'] is not None and r['number_score']>=.90 and r['answer_score']>=.90]
        correct=lambda r:r['number_value']==r['question_number'] and r['answer_value']==r['answer']
        result.append({'split':split,'n':len(group),'answer_correct':sum(r['answer_value']==r['answer'] for r in group),
                       'pair_correct':sum(correct(r) for r in group),
                       'answer_accuracy':sum(r['answer_value']==r['answer'] for r in group)/len(group),
                       'pair_accuracy':sum(correct(r) for r in group)/len(group),
                       'accepted':len(accepted),'accepted_correct':sum(correct(r) for r in accepted),
                       'accepted_wrong':sum(not correct(r) for r in accepted),
                       'accepted_pair_accuracy':sum(correct(r) for r in accepted)/len(accepted) if accepted else None,
                       'number_mismatches':[r['source_key'] for r in group if r['number_value'] is not None and r['number_value']!=r['question_number']]})
    return result


def main():
    import cv2,numpy as np
    from rapidocr_onnxruntime import RapidOCR
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--work',required=True)
    parser.add_argument('--tesseract',type=Path,default=Path('C:/Program Files/Tesseract-OCR/tesseract.exe'))
    args=parser.parse_args();base=local_path(args.work);samples=controls(base)
    images={};crops=[]
    for sample in samples:
        path=sample['image']
        if path not in images:images[path]=cv2.imread(path)
        for kind in ['question','answer']:
            x0,y0,x1,y1=sample[kind+'_bbox_px'];crop=images[path][y0:y1,x0:x1]
            crops.append((sample['source_key'],kind,crop))
    methods=[];ocr=RapidOCR();rapid=[]
    for sample in samples:
        r=dict(sample)
        for kind in ['question','answer']:
            x0,y0,x1,y1=sample[kind+'_bbox_px'];reading=recognize_cell(ocr,images[sample['image']][y0:y1,x0:x1])
            prefix='number' if kind=='question' else 'answer'
            # Evaluate raw first-pass accuracy separately from the consensus filter.
            text=reading['reads'][0]['text'];value=int(text) if re.fullmatch(r'[0-9]+',text) else None
            r[prefix+'_value']=value;r[prefix+'_score']=min(x['score'] for x in reading['reads']) if reading['value']==value else 0
            r[prefix+'_reads']=reading['reads']
        rapid.append(r)
    methods.append({'method':'rapid_original_otsu','engine':'RapidOCR 1.2.3','metrics':metrics(rapid),'records':rapid})
    for profile,psm in [('original',7),('clahe_otsu_3x',7),('adaptive_3x',13)]:
        folder=base/'benchmark-images'/profile;folder.mkdir(parents=True)
        files=[]
        for key,kind,crop in crops:
            gray=cv2.cvtColor(crop,cv2.COLOR_BGR2GRAY)
            if profile=='clahe_otsu_3x':
                gray=cv2.createCLAHE(clipLimit=2.0,tileGridSize=(4,4)).apply(gray)
                gray=cv2.resize(gray,None,fx=3,fy=3,interpolation=cv2.INTER_CUBIC)
                gray=cv2.threshold(gray,0,255,cv2.THRESH_BINARY+cv2.THRESH_OTSU)[1]
            elif profile=='adaptive_3x':
                gray=cv2.resize(gray,None,fx=3,fy=3,interpolation=cv2.INTER_CUBIC)
                gray=cv2.adaptiveThreshold(gray,255,cv2.ADAPTIVE_THRESH_GAUSSIAN_C,cv2.THRESH_BINARY,31,11)
            target=folder/(key.replace(':','_')+'-'+kind+'.png');cv2.imwrite(str(target),gray);files.append(target.resolve())
        input_file=folder/'input.txt';input_file.write_text('\n'.join(str(p) for p in files),encoding='utf-8')
        run=subprocess.run([str(args.tesseract),str(input_file.resolve()),str((folder/'result').resolve()),'-l','eng','--psm',str(psm),'-c','tessedit_char_whitelist=0123456789','tsv'],capture_output=True,text=True)
        if run.returncode:raise RuntimeError(run.stderr[-2000:])
        words={}
        with (folder/'result.tsv').open(encoding='utf-8') as stream:
            for row in csv.DictReader(stream,delimiter='\t'):
                if row['level']=='5' and row['text'].strip():words.setdefault(int(row['page_num']),[]).append(row)
        records=[]
        for i,sample in enumerate(samples):
            r=dict(sample)
            for j,kind in enumerate(['number','answer']):
                tokens=words.get(2*i+j+1,[])
                text=tokens[0]['text'].strip() if len(tokens)==1 else ''
                r[kind+'_value']=int(text) if re.fullmatch(r'[0-9]+',text) else None
                r[kind+'_score']=float(tokens[0]['conf'])/100 if len(tokens)==1 else 0
                r[kind+'_tokens']=tokens
            records.append(r)
        method={'method':'tesseract_'+profile,'engine':'Tesseract 5.4.0','psm':psm,'metrics':metrics(records),'records':records}
        methods.append(method);print(profile,json.dumps(method['metrics'][1],ensure_ascii=False),flush=True)
    by_method={m['method']:{r['source_key']:r for r in m['records']} for m in methods}
    agreement=[]
    for sample in samples:
        key=sample['source_key'];a=by_method['rapid_original_otsu'][key];b=by_method['tesseract_original'][key]
        agrees=a['number_value']==b['number_value'] and a['answer_value']==b['answer_value']
        r=dict(sample)
        for field in ['number_value','answer_value']:r[field]=a[field] if agrees else None
        r['number_score']=min(a['number_score'],b['number_score']) if agrees else 0
        r['answer_score']=min(a['answer_score'],b['answer_score']) if agrees else 0
        agreement.append(r)
    am=metrics(agreement);hold=next(m for m in am if m['split']=='holdout')
    # Predeclared minimum prevents high confidence on a tiny accepted subset
    # from silently enabling automatic publication of thousands of answers.
    policy={'minimum_holdout_accepted':50,'maximum_observed_holdout_errors':0,
            'observed_holdout_accepted':hold['accepted'],'observed_holdout_wrong':hold['accepted_wrong'],
            'source_section_anchor_required':True,'number_and_answer_same_column_required':True,
            'printed_number_exact_match_required':True,'unique_key_and_no_structure_issues_required':True,
            'automatic_confirmation_enabled':hold['accepted']>=50 and hold['accepted_wrong']==0,
            'note':'Zero observed errors is not proof of whole-bank accuracy; anchor and ambiguity checks remain mandatory.'}
    write_json(base/'benchmark.json',{'control_count':len(samples),'methods':methods,'independent_engine_agreement':am,'policy':policy,
                                     'split':'Development sections 1-3 (132); holdout sections 4-7 and 8.2 (79). No threshold tuning on holdout.'})
    print('POLICY',json.dumps(policy,ensure_ascii=False),flush=True)


if __name__=='__main__':main()
