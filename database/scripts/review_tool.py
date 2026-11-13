"""Local scan reviewer. Writes supplemental events only; baseline approvals are immutable."""
from __future__ import annotations
import argparse,io,json,secrets,threading,uuid
from datetime import datetime,timezone
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse,parse_qs

from import_official import ROOT,local_path,sha,write_json


def valid_box(box,width,height):
    return isinstance(box,list) and len(box)==4 and all(type(v) in (int,float) for v in box) and 0<=box[0]<box[2]<=width and 0<=box[1]<box[3]<=height


def verified_label_options(question,repair,question_hash,pdf_hash):
    """Apply explicit native-PDF label review without inventing ordinals from order."""
    original=question.get('unlabeled_options',[]);options=repair.get('options',[]);proof=repair.get('label_evidence',[])
    if question.get('options') or not 2<=len(original)<=5:raise ValueError('Only unresolved source labels may be repaired')
    if repair.get('reviewed') is not True or repair.get('question_json_sha256')!=question_hash or repair.get('question_pdf_sha256')!=pdf_hash:
        raise ValueError('Source label repair provenance mismatch')
    if len(options)!=len(original) or len(proof)!=len(original) or [o['ordinal'] for o in options]!=list(range(1,len(options)+1)):
        raise ValueError('Incomplete explicit label review')
    for old,new,label in zip(original,options,proof,strict=True):
        if old['body']!=new['body'] or label.get('ordinal')!=new['ordinal'] or label.get('source_page')!=old['source_page']:
            raise ValueError('Recovered label does not match source option')
        image=(ROOT/label['image_path']).resolve()
        if not image.is_relative_to((ROOT/'database/generated').resolve()) or sha(image)!=label['image_sha256']:
            raise ValueError('Native label evidence changed')
        a,b=old['source_bbox'],label['source_bbox']
        if abs((a[1]+a[3]-b[1]-b[3])/2)>10 or b[2]>a[0]+2:
            raise ValueError('Native label is not aligned beside the source option')
    return options


class ReviewStore:
    def __init__(self,work,bank):
        self.work=work;self.bank=bank;self.lock=threading.Lock()
        self.events=work/'review-events';self.events.mkdir(exist_ok=True)
        self.token=secrets.token_urlsafe(32)
        self.summary=json.loads((bank/'report.json').read_text(encoding='utf-8'))
        for kind,identity in [('questions',bank/'pages/source.json'),('answers',bank/'key/source.json')]:
            source=json.loads(identity.read_text(encoding='utf-8'))
            if sha(Path(source['path']))!=self.summary['source_hashes'][kind]:raise ValueError('Original PDF changed')
        self.records={};self.protected=set();self.fragments={};self.pages={}
        self.label_boxes={}
        for section in self.summary['sections']:
            path=ROOT/section['json'];data=json.loads(path.read_text(encoding='utf-8'))
            for q in data['questions']:
                if q.get('correct_ordinal') is not None:self.protected.add(q['source_key'])
                else:self.records[q['source_key']]={**q,'source_json':str(path.relative_to(ROOT)).replace('\\','/'),'source_json_sha256':sha(path)}
        for path in sorted((work/'option-label-repairs').glob('*.json')):
            repair=json.loads(path.read_text(encoding='utf-8'));q=self.records[repair['source_key']]
            options=verified_label_options(q,repair,q['source_json_sha256'],self.summary['source_hashes']['questions'])
            q['original_unlabeled_options']=q.pop('unlabeled_options');q['options']=options
            q['source_option_repair']={'path':str(path.relative_to(ROOT)).replace('\\','/'),'sha256':sha(path)}
        for path in sorted((bank/'key').glob('page-*.json')):
            data=json.loads(path.read_text(encoding='utf-8'))
            self.pages[data['page']]=bank/'key'/f'page-{data["page"]:02}.png'
            for f in data['fragments']:self.fragments[f['fragment_id']]=f

    def latest(self):
        latest={}
        for path in sorted(self.events.glob('*.json')):
            event=json.loads(path.read_text(encoding='utf-8'))
            previous=latest.get(event['source_key'])
            if previous is None or event['created_at']>previous['created_at']:latest[event['source_key']]=event
        return latest

    def stats(self):
        confirmed=sum(e['action']=='confirm' for e in self.latest().values())
        return {'baseline_confirmed':len(self.protected),'supplemental_confirmed':confirmed,
                'remaining':len(self.records)-confirmed,'total_confirmed':len(self.protected)+confirmed}

    def selection(self,payload):
        if payload.get('cross_page_pair'):
            # A printed question row and its answer row can straddle PDF pages.
            # Compose exact source crops and retain every original coordinate/hash.
            import hashlib
            from PIL import Image
            sources={};crops={}
            for kind in ['label','question','answer']:
                spec=payload['cross_page_pair'][kind];path=self.pages[int(spec['page'])]
                with Image.open(path) as im:
                    box=spec['bbox_px']
                    if not valid_box(box,*im.size):raise ValueError('Invalid cross-page source rectangle')
                    crops[kind]=im.convert('RGB').crop(tuple(box))
                sources[kind]={'page':int(spec['page']),'bbox_px':box,
                               'scan_path':str(path.relative_to(ROOT)).replace('\\','/'),'scan_sha256':sha(path)}
            width=max(c.width for c in crops.values())+20
            height=sum(c.height for c in crops.values())+40
            canvas=Image.new('RGB',(width,height),'white');boxes={};y=10
            for kind in ['label','question','answer']:
                crop=crops[kind];canvas.paste(crop,(10,y));boxes[kind+'_bbox_px']=[10,y,10+crop.width,y+crop.height];y+=crop.height+10
            identity=hashlib.sha256(json.dumps(sources,sort_keys=True).encode()).hexdigest()
            image=self.work/'cross-page-evidence'/f'{identity}.png';image.parent.mkdir(exist_ok=True)
            if not image.exists():
                with image.open('xb') as stream:canvas.save(stream,format='PNG')
            return image,{'source_page':sources['answer']['page'],'pixel_size':[width,height],
                          'alignment':None,**boxes,'source_slices':sources,
                          'note':'Unmodified source crops; printed number and answer lie on adjacent PDF pages.'}
        if payload.get('fragment_id'):
            f=self.fragments[payload['fragment_id']];r=int(payload['row']);c=int(payload['column'])
            if r<0 or c<0:raise ValueError('Negative cell index')
            cell=f['rows'][r][c]
            image=(self.bank/f['page_image']).resolve()
            # Only serve the fragment's known source image, never arbitrary paths.
            if not image.is_relative_to(self.bank.resolve()) or sha(image)!=f['page_sha256']:raise ValueError('Scan changed')
            if f['fragment_id'] not in self.label_boxes:
                import cv2,numpy as np
                from batch_official import peaks
                first=f['rows'][0][0]['question_bbox_px'];first_number=first[0]
                y0,y1=f['bbox_px'][1],f['bbox_px'][3]
                raw=cv2.imread(str(image));binary=cv2.threshold(cv2.cvtColor(raw[y0:y1],cv2.COLOR_BGR2GRAY),180,255,cv2.THRESH_BINARY_INV)[1]
                vertical=cv2.morphologyEx(binary,cv2.MORPH_OPEN,cv2.getStructuringElement(cv2.MORPH_RECT,(1,25)))
                lines=peaks(np.count_nonzero(vertical,axis=0),(y1-y0)*.2,gap=5)
                possible=[x for x in lines if f['bbox_px'][0]+30<x<first_number-20]
                expected=first_number-1.5*(first[2]-first[0])
                right=min(possible,key=lambda x:abs(x-expected)) if possible else expected
                self.label_boxes[f['fragment_id']]=[f['bbox_px'][0]+9,y0+6,right-7,y1-6]
            label=self.label_boxes[f['fragment_id']]
            return image,{'source_page':f['page'],'fragment_id':f['fragment_id'],'row':r,'column':c,
                          'question_bbox_px':cell['question_bbox_px'],'answer_bbox_px':cell['answer_bbox_px'],
                          'label_bbox_px':label,'pixel_size':f['pixel_size'],'alignment':f.get('alignment'),
                          'ocr_question':cell['question'],'ocr_answer':cell['answer'],
                          'label_ocr':f.get('label_reads',[])}
        page=int(payload['page']);image=self.pages[page]
        from PIL import Image
        with Image.open(image) as im:width,height=im.size
        boxes={k:payload.get(k) for k in ['question_bbox_px','answer_bbox_px','label_bbox_px']}
        if not all(valid_box(b,width,height) for b in boxes.values()):raise ValueError('Select three valid scan rectangles')
        return image,{'source_page':page,'pixel_size':[width,height],'alignment':None,**boxes}

    def confirm(self,payload):
        key=payload.get('source_key')
        if key in self.protected:raise ValueError('Previously confirmed record is immutable')
        if key not in self.records:raise ValueError('Unknown pending record')
        q=self.records[key];ordinal=payload.get('correct_ordinal')
        if type(ordinal) is not int or ordinal not in [o['ordinal'] for o in q['options']]:raise ValueError('Choose an existing numbered option')
        if q.get('unlabeled_options'):raise ValueError('Source option labels are unresolved; cannot confirm this record')
        if payload.get('identity_checked') is not True or payload.get('answer_read_from_scan') is not True:raise ValueError('Explicit visual attestations required')
        image,evidence=self.selection(payload)
        qb=evidence['question_bbox_px'];ab=evidence['answer_bbox_px']
        if qb[3]>ab[1] or abs((qb[0]+qb[2])-(ab[0]+ab[2]))/2>max(qb[2]-qb[0],ab[2]-ab[0])*.6:
            raise ValueError('Number and answer must be vertically paired in the same column')
        if sha(ROOT/q['source_json'])!=q['source_json_sha256']:raise ValueError('Question data changed')
        if q.get('source_option_repair') and sha(ROOT/q['source_option_repair']['path'])!=q['source_option_repair']['sha256']:
            raise ValueError('Option label review changed')
        supporting=[]
        for item in payload.get('supporting_evidence',[]):
            path=(ROOT/item['path']).resolve()
            if not path.is_relative_to((ROOT/'database/generated').resolve()) or sha(path)!=item['sha256']:
                raise ValueError('Supporting evidence changed')
            supporting.append(item)
        extra=[]
        for anchor in payload.get('additional_visual_evidence',[]):
            from PIL import Image
            anchor_image=self.pages[int(anchor['page'])]
            with Image.open(anchor_image) as source:width,height=source.size
            if not valid_box(anchor.get('bbox_px'),width,height):raise ValueError('Invalid additional source rectangle')
            extra.append({'page':int(anchor['page']),'bbox_px':anchor['bbox_px'],
                          'scan_path':str(anchor_image.relative_to(ROOT)).replace('\\','/'),
                          'scan_sha256':sha(anchor_image),'note':str(anchor.get('note',''))[:500]})
        event={'id':str(uuid.uuid4()),'created_at':datetime.now(timezone.utc).isoformat(),'action':'confirm',
               'source_key':key,'correct_ordinal':ordinal,'method':'explicit_visual_review',
               'reviewer':str(payload.get('reviewer','Local visual reviewer'))[:200],
               'identity_checked':True,'answer_read_from_scan':True,'source_hashes':self.summary['source_hashes'],
               'question_json':q['source_json'],'question_json_sha256':q['source_json_sha256'],
               'scan_path':str(image.relative_to(ROOT)).replace('\\','/'),'scan_sha256':sha(image),'evidence':evidence}
        if extra:event['additional_visual_evidence']=extra
        if supporting:event['supporting_evidence']=supporting
        if q.get('source_option_repair'):event['source_option_repair']=q['source_option_repair']
        with self.lock:write_json(self.events/f'{event["id"]}.json',event)
        return event


def serve(work,bank,port):
    store=ReviewStore(work,bank)
    html=(Path(__file__).parent/'review_ui.html').read_bytes()
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def send(self,value,status=200,kind='application/json; charset=utf-8'):
            body=value if isinstance(value,bytes) else json.dumps(value,ensure_ascii=False).encode()
            try:
                self.send_response(status);self.send_header('Content-Type',kind);self.send_header('Content-Length',str(len(body)))
                self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff');self.end_headers();self.wfile.write(body)
            except (BrokenPipeError,ConnectionResetError,ConnectionAbortedError):
                pass  # Switching a scan can cancel in-flight image requests.
        def do_GET(self):
            try:
                parsed=urlparse(self.path);params={k:v[-1] for k,v in parse_qs(parsed.query).items()}
                if parsed.path=='/':return self.send(html,kind='text/html; charset=utf-8')
                if parsed.path=='/api/meta':
                    saved={k for k,event in store.latest().items() if event['action']=='confirm'}
                    return self.send({'token':store.token,'stats':store.stats(),'records':[{'source_key':k,'section_id':q['section_id'],'number':q['question_number'],'saved':k in saved} for k,q in store.records.items()],
                                      'fragments':[{'id':f['fragment_id'],'page':f['page'],'section':f.get('section_id_candidate'),'rows':len(f['rows'])} for f in store.fragments.values()]})
                if parsed.path=='/api/item':
                    q=store.records[params['key']];return self.send({'question':q,'saved':store.latest().get(params['key'])})
                if parsed.path=='/api/fragment':return self.send(store.fragments[params['id']])
                if parsed.path=='/api/export':return self.send({'baseline_confirmed':len(store.protected),'stats':store.stats(),'supplemental_reviews':list(store.latest().values()),'baseline_modified':False})
                if parsed.path in ['/api/crop','/api/page']:
                    from PIL import Image,ImageOps,ImageEnhance
                    if parsed.path=='/api/page':
                        path=store.pages[int(params['page'])];im=Image.open(path).convert('RGB')
                    else:
                        selection=json.loads(params['selection']);path,evidence=store.selection(selection)
                        kind=params.get('part','context')
                        qb=evidence['question_bbox_px'];ab=evidence['answer_bbox_px'];lb=evidence['label_bbox_px']
                        bbox=qb if kind=='question' else ab if kind=='answer' else lb if kind=='label' else [lb[0],max(0,qb[1]-5),evidence['pixel_size'][0]*.68,min(evidence['pixel_size'][1],ab[3]+5)]
                        im=Image.open(path).convert('RGB').crop(tuple(bbox))
                        if kind=='label':
                            from PIL import ImageOps
                            ink=ImageOps.grayscale(im).point(lambda p:255 if p<145 else 0)
                            tight=ink.getbbox()
                            if tight:im=im.crop((max(0,tight[0]-4),max(0,tight[1]-4),min(im.width,tight[2]+4),min(im.height,tight[3]+4)))
                    profile=params.get('profile','original')
                    if profile=='contrast':im=ImageEnhance.Contrast(ImageOps.autocontrast(im)).enhance(1.8)
                    elif profile=='binary':im=ImageOps.grayscale(ImageOps.autocontrast(im)).point(lambda p:255 if p>175 else 0)
                    stream=io.BytesIO();im.save(stream,format='PNG');im.close();return self.send(stream.getvalue(),kind='image/png')
                return self.send({'error':'Not found'},404)
            except (KeyError,ValueError,IndexError,OSError,TypeError) as error:return self.send({'error':str(error)},400)
        def do_POST(self):
            if self.headers.get('X-Review-Token')!=store.token:return self.send({'error':'Local review token required'},403)
            origin=self.headers.get('Origin')
            if origin and origin not in [f'http://127.0.0.1:{port}',f'http://localhost:{port}']:return self.send({'error':'Wrong origin'},403)
            try:
                size=int(self.headers.get('Content-Length','0'))
                if size>20000:raise ValueError('Request too large')
                payload=json.loads(self.rfile.read(size))
                if self.path=='/api/confirm':
                    event=store.confirm(payload);return self.send({'event':event,'stats':store.stats()})
                return self.send({'error':'Not found'},404)
            except (KeyError,ValueError,IndexError,OSError,TypeError) as error:return self.send({'error':str(error)},400)
    server=ThreadingHTTPServer(('127.0.0.1',port),Handler)
    print(f'Review tool: http://127.0.0.1:{port} (baseline {len(store.protected)} immutable approvals)',flush=True)
    server.serve_forever()


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--work',default='ocr-review');parser.add_argument('--bank',default='full-bank');parser.add_argument('--port',type=int,default=8765)
    args=parser.parse_args();serve(local_path(args.work),local_path(args.bank),args.port)
