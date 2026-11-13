"""Exploratory ink isolation; not an untouched holdout or automatic approval rule."""
import argparse,csv,json,re,subprocess
from pathlib import Path
from import_official import local_path,write_json
from ocr_benchmark import metrics


def main():
    import cv2,numpy as np
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--work',default='ocr-review');args=parser.parse_args()
    base=local_path(args.work);samples=json.loads((base/'controls.json').read_text(encoding='utf-8'))
    folder=base/'benchmark-images/ink_isolation_4x';folder.mkdir(parents=True)
    images={};paths=[]
    for sample in samples:
        if sample['image'] not in images:images[sample['image']]=cv2.imread(sample['image'])
        for kind in ['question','answer']:
            x0,y0,x1,y1=sample[kind+'_bbox_px'];image=images[sample['image']][y0:y1,x0:x1]
            gray=cv2.cvtColor(image,cv2.COLOR_BGR2GRAY);binary=cv2.threshold(gray,0,255,cv2.THRESH_BINARY_INV+cv2.THRESH_OTSU)[1]
            n,labels,stats,_=cv2.connectedComponentsWithStats(binary,8)
            keep=[]
            for i,s in enumerate(stats[1:],1):
                x,y,w,h,area=s
                if area>=6 and h>=gray.shape[0]*.35 and w<gray.shape[1]*.8:keep.append(i)
            if keep:
                mask=np.isin(labels,keep);yy,xx=np.where(mask)
                cleaned=np.full_like(gray,255);cleaned[mask]=gray[mask]
                gray=cleaned[min(yy):max(yy)+1,min(xx):max(xx)+1]
            gray=cv2.copyMakeBorder(gray,5,5,5,5,cv2.BORDER_CONSTANT,value=255)
            gray=cv2.resize(gray,None,fx=4,fy=4,interpolation=cv2.INTER_CUBIC)
            path=folder/(sample['source_key'].replace(':','_')+'-'+kind+'.png');cv2.imwrite(str(path),gray);paths.append(path.resolve())
    (folder/'input.txt').write_text('\n'.join(map(str,paths)),encoding='utf-8')
    result=subprocess.run(['C:/Program Files/Tesseract-OCR/tesseract.exe',str((folder/'input.txt').resolve()),str((folder/'result').resolve()),'-l','eng','--psm','8','-c','tessedit_char_whitelist=0123456789','tsv'],capture_output=True,text=True)
    if result.returncode:raise RuntimeError(result.stderr)
    tokens={}
    with (folder/'result.tsv').open(encoding='utf-8') as stream:
        for row in csv.DictReader(stream,delimiter='\t'):
            if row['level']=='5' and row['text'].strip():tokens.setdefault(int(row['page_num']),[]).append(row)
    records=[]
    for i,sample in enumerate(samples):
        row=dict(sample)
        for j,prefix in enumerate(['number','answer']):
            words=tokens.get(2*i+j+1,[]);text=words[0]['text'].strip() if len(words)==1 else ''
            row[prefix+'_value']=int(text) if re.fullmatch(r'[0-9]+',text) else None
            row[prefix+'_score']=float(words[0]['conf'])/100 if len(words)==1 else 0
        records.append(row)
    report={'method':'tesseract_ink_isolation_4x','metrics':metrics(records),'records':records,
            'exploratory_only':True,'automatic_confirmation_enabled':False,
            'limitation':'Designed after initial holdout results were inspected; requires a fresh independent validation set.'}
    write_json(base/'benchmark-ink.json',report)
    print(json.dumps(report['metrics'],ensure_ascii=False,indent=2))


if __name__=='__main__':main()
