"""Cache OCR of every visible key fragment; OCR results are candidates, never approvals."""
from pathlib import Path
import argparse,json,re
from import_official import local_path,sha,write_json
from batch_official import peaks,recognize_cell,key_label_id


def main():
    import cv2,numpy as np,pdfplumber
    from rapidocr_onnxruntime import RapidOCR
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pdf',type=Path,required=True);parser.add_argument('--work',required=True)
    args=parser.parse_args();base=local_path(args.work);folder=base/'key';folder.mkdir(exist_ok=True)
    identity=folder/'source.json'
    if identity.exists():
        if json.loads(identity.read_text(encoding='utf-8'))['sha256']!=sha(args.pdf):raise ValueError('Key PDF changed')
    else:write_json(identity,{'path':str(args.pdf.resolve()),'sha256':sha(args.pdf)})
    ids={s['section_id'] for s in json.loads((base/'section-index.json').read_text(encoding='utf-8'))['sections']}
    ocr=RapidOCR()
    with pdfplumber.open(args.pdf) as pdf:
        for n,page in enumerate(pdf.pages,1):
            output=folder/f'page-{n:02}.json'
            if output.exists():print(f'Skip OCR page {n}',flush=True);continue
            target=folder/f'page-{n:02}.png';page.to_image(resolution=240).save(target)
            im=cv2.imread(str(target));h,w=im.shape[:2]
            binary=cv2.threshold(cv2.cvtColor(im,cv2.COLOR_BGR2GRAY),180,255,cv2.THRESH_BINARY_INV)[1]
            horizontal=cv2.morphologyEx(binary,cv2.MORPH_OPEN,cv2.getStructuringElement(cv2.MORPH_RECT,(150,1)))
            rows=peaks(np.count_nonzero(horizontal[:,int(w*.21):int(w*.65)],axis=1),w*.20)
            bounds=peaks(np.count_nonzero(horizontal[:,int(w*.04):int(w*.11)],axis=1),w*.05)
            alignment=None
            if len(rows)<4:
                segments=cv2.HoughLinesP(binary,1,np.pi/180,threshold=100,minLineLength=int(w*.3),maxLineGap=20)
                angles=[]
                for segment in ([] if segments is None else segments.reshape(-1,4)):
                    x0,y0,x1,y1=segment;angle=float(np.degrees(np.arctan2(y1-y0,x1-x0)))
                    if abs(angle)<3:angles.append(angle)
                if angles:
                    angle=float(np.median(angles));matrix=cv2.getRotationMatrix2D((w/2,h/2),angle,1)
                    raw_target=target
                    im=cv2.warpAffine(im,matrix,(w,h),borderValue=(255,255,255))
                    target=folder/f'page-{n:02}-deskew.png';cv2.imwrite(str(target),im)
                    alignment={'angle_degrees':angle,'matrix_original_to_processed':matrix.tolist(),
                               'original_image':str(raw_target.relative_to(base)).replace('\\','/'),
                               'original_sha256':sha(raw_target)}
                    binary=cv2.threshold(cv2.cvtColor(im,cv2.COLOR_BGR2GRAY),180,255,cv2.THRESH_BINARY_INV)[1]
                    horizontal=cv2.morphologyEx(binary,cv2.MORPH_OPEN,cv2.getStructuringElement(cv2.MORPH_RECT,(150,1)))
                    rows=peaks(np.count_nonzero(horizontal[:,int(w*.21):int(w*.65)],axis=1),w*.20)
                    bounds=peaks(np.count_nonzero(horizontal[:,int(w*.04):int(w*.11)],axis=1),w*.05)
            if not rows or not bounds:
                write_json(output,{'page':n,'source_sha256':sha(args.pdf),'fragments':[],
                                   'alignment':alignment,'diagnostics':[{'code':'table_grid_unresolved','page':n}]})
                print(f'OCR page {n}: unresolved grid; checkpoint saved',flush=True)
                continue
            if rows and bounds:
                if rows[0]<bounds[0]-8:bounds.insert(0,rows[0])
                if rows[-1]>bounds[-1]+8:bounds.append(rows[-1])
            fragments=[];diagnostics=[]
            for fi,(y0,y1) in enumerate(zip(bounds,bounds[1:])):
                vertical=cv2.morphologyEx(binary[y0:y1],cv2.MORPH_OPEN,cv2.getStructuringElement(cv2.MORPH_RECT,(1,25)))
                xs=peaks(np.count_nonzero(vertical,axis=0),(y1-y0)*.2,gap=5)
                fragment={'fragment_id':f'{n}:{fi}','page':n,'bbox_px':[min(xs,default=0),y0,max(xs,default=w),y1],
                          'page_image':str(target.relative_to(base)).replace('\\','/'),'page_sha256':sha(target),
                          'pixel_size':[w,h],'pdf_size':[page.width,page.height],'issues':[],'rows':[]}
                fragment['alignment']=alignment
                if len(xs)!=11:
                    fragment['issues'].append('unresolved_grid_columns')
                    fragment['detected_columns']=xs;fragments.append(fragment);continue
                top=max(0,y0-55) if y0==rows[0] else y0+5
                bottom=min(h,y1+25) if y1==rows[-1] else y1-5
                label=im[top:bottom,xs[0]+8:xs[1]-8]
                # Preserve both label reads; do not promote a single uncertain label.
                labels=[]
                for variant in [label,cv2.cvtColor(cv2.threshold(cv2.cvtColor(label,cv2.COLOR_BGR2GRAY),0,255,cv2.THRESH_BINARY+cv2.THRESH_OTSU)[1],cv2.COLOR_GRAY2BGR)]:
                    detected,_=ocr(variant,text_score=.1);text=' '.join(r[1] for r in (detected or []))
                    labels.append({'text':text,'section_id':key_label_id(text)})
                sid=labels[0]['section_id'] if labels[0]['section_id']==labels[1]['section_id'] else None
                fragment['label_reads']=labels
                fragment['section_id_candidate']=sid if sid in ids else None
                if fragment['section_id_candidate'] is None:fragment['issues'].append('section_label_needs_visual_review')
                yy=sorted({y0,y1}|{v for v in rows if y0+4<v<y1-4})
                if (len(yy)-1)%2:fragment['issues'].append('odd_table_row_count')
                for ri in range(0,len(yy)-2,2):
                    cells=[]
                    for col in range(2,len(xs)-1):
                        boxes=[[xs[col]+5,yy[ri]+5,xs[col+1]-5,yy[ri+1]-5],
                               [xs[col]+5,yy[ri+1]+5,xs[col+1]-5,yy[ri+2]-5]]
                        reads=[]
                        for box in boxes:
                            a,b,c,d=box
                            if c<=a or d<=b:reads.append({'value':None,'reads':[]});continue
                            reads.append(recognize_cell(ocr,im[b:d,a:c]))
                        cells.append({'question':reads[0],'answer':reads[1],
                                      'question_bbox_px':boxes[0],'answer_bbox_px':boxes[1],
                                      'row':ri//2,'column':col-2})
                    fragment['rows'].append(cells)
                fragments.append(fragment)
            write_json(output,{'page':n,'source_sha256':sha(args.pdf),'fragments':fragments,'diagnostics':diagnostics,'alignment':alignment,
                               'confirmation_policy':'OCR candidates only; external visual verification required'})
            print(f'OCR page {n}/{len(pdf.pages)}: {len(fragments)} fragments, {sum(len(r) for f in fragments for r in f["rows"])} cells',flush=True)
            page.close()


if __name__=='__main__':main()
