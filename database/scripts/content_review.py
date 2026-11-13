"""Local content review workstation. Append-only evidence; no edits to bank or answers."""
from __future__ import annotations
import argparse,io,json,secrets,threading,uuid
from datetime import datetime,timezone
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs,urlparse
from PIL import Image,ImageDraw,ImageFont
from bank_adapter import COMPONENTS,fingerprint,Context
from quality_audit import PDFSource
from import_official import ROOT,local_path,sha,write_json

VISUAL_PARTS=('text','options','images','category')


def load_records(work):
    return {r['source_key']:r for path in sorted((work/'sections').glob('*.json'))
            for r in json.loads(path.read_text(encoding='utf-8'))['records']}


def visual_state(row,part,event=None):
    # A documented new problem overrides an inherited approval in this audit
    # overlay, without changing the original reviewed data.
    return event['decision'] if event else row['verification'][part]['visual']


def wrap(text,font,width):
    lines=[];line='';draw=ImageDraw.Draw(Image.new('RGB',(1,1)))
    for word in text.split():
        proposal=(line+' '+word).strip()
        if line and draw.textlength(proposal,font=font)>width:lines.append(line);line=word
        else:line=proposal
    if line:lines.append(line)
    return lines


class ContentStore:
    def __init__(self,work,font_path=None):
        self.work=Path(work).resolve();self.identity=json.loads((self.work/'run.json').read_text(encoding='utf-8'))
        self.bank_path=(ROOT/self.identity['bank_path']).resolve();self.pdf_path=(ROOT/self.identity['pdf_path']).resolve()
        if not self.bank_path.is_relative_to(ROOT) or not self.pdf_path.is_relative_to(ROOT):raise ValueError('Invalid source path')
        if sha(self.bank_path)!=self.identity['bank_sha256'] or sha(self.pdf_path)!=self.identity['pdf_sha256']:raise ValueError('Review source changed')
        bank=json.loads(self.bank_path.read_text(encoding='utf-8'));canonical={q['source_key']:q for q in bank['records']}
        self.records=load_records(self.work)
        if set(self.records)!=set(canonical) or any(r['record']!=canonical[k] for k,r in self.records.items()):raise ValueError('Audit payload differs from canonical bank')
        self.events=self.work/'visual-events';self.events.mkdir(exist_ok=True)
        self.evidence=self.work/'visual-evidence';self.evidence.mkdir(exist_ok=True)
        self.token=secrets.token_urlsafe(32);self.lock=threading.RLock()
        self.file_checks={}
        self.font_path=font_path or next((p for p in [Path('C:/Windows/Fonts/arial.ttf'),Path('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf')] if p.exists()),None)
        if self.font_path is None:raise ValueError('A Unicode font is required')
    def verify_evidence_file(self,path,digest):
        path=path.resolve()
        if not path.is_relative_to(self.evidence):raise ValueError('Evidence path outside this audit')
        stat=path.stat();stamp=(stat.st_size,stat.st_mtime_ns)
        if self.file_checks.get((path,digest))!=stamp:
            if sha(path)!=digest:raise ValueError('Visual evidence changed')
            self.file_checks[(path,digest)]=stamp
    def latest(self):
        result={}
        for path in sorted(self.events.glob('*.json')):
            event=json.loads(path.read_text(encoding='utf-8'));key=(event['source_key'],event['component'])
            if (event['bank_sha256']!=self.identity['bank_sha256'] or event['pdf_sha256']!=self.identity['pdf_sha256'] or
                key[0] not in self.records or key[1] not in VISUAL_PARTS or event['decision'] not in {'verified','needs_review'}):
                raise ValueError('Review event identity or component invalid')
            proof=(ROOT/event['evidence']['path']).resolve()
            self.verify_evidence_file(proof,event['evidence']['sha256'])
            manifest=json.loads(proof.read_text(encoding='utf-8'))
            if manifest['audit_record_sha256']!=fingerprint(self.records[key[0]]):raise ValueError('Reviewed audit record changed')
            for item in manifest['files']:self.verify_evidence_file(ROOT/item['path'],item['sha256'])
            if key not in result or event['created_at']>result[key]['created_at']:result[key]=event
        return result
    def supporting_images(self,key):
        q=self.records[key]['record'];images=list(q.get('source_renders',[]));ctx=Context()
        if q.get('source_option_repair'):
            ref=q['source_option_repair'];repair=ctx.load(ref['path'],ref['sha256'])
            images += [{'path':label['image_path'],'sha256':label['image_sha256'],
                        'label':'Previously reviewed native PDF ordinal '+str(label['ordinal'])} for label in repair['label_evidence']]
        for im in images:ctx.verify(im['path'],im['sha256'],image=True)
        return images
    def render_evidence(self,key):
        with self.lock:
            row=self.records[key];q=row['record'];name=key.replace(':','-');manifest=self.evidence/(name+'.json')
            if manifest.exists():
                existing=json.loads(manifest.read_text(encoding='utf-8'))
                if existing['bank_sha256']!=self.identity['bank_sha256'] or existing['pdf_sha256']!=self.identity['pdf_sha256']:raise ValueError('Stale visual evidence')
                for item in existing['files']:
                    if sha(ROOT/item['path'])!=item['sha256']:raise ValueError('Visual evidence image changed')
                return existing
            source=PDFSource(self.pdf_path);fragments=[];files=[]
            try:
                for i,spec in enumerate(row['source_fragments']):
                    p=source.page(spec['page']);im=source.render(spec['page']);x0,y0,x1,y1=spec['bbox']
                    crop=im.crop((round(x0*im.width/p['width']),round(y0*im.height/p['height']),round(x1*im.width/p['width']),round(y1*im.height/p['height'])))
                    path=self.evidence/f'{name}-source-{i+1}.png';crop.save(path);fragments.append(crop)
                    files.append({'kind':'pdf_fragment','page':spec['page'],'bbox':spec['bbox'],'path':path.relative_to(ROOT).as_posix(),'sha256':sha(path)})
                    # Preserve the full-resolution evidence file; fit only its
                    # display copy into the left half of the comparison sheet.
                    crop.thumbnail((920,100000))
            finally:source.close()
            font=ImageFont.truetype(str(self.font_path),23);small=ImageFont.truetype(str(self.font_path),19)
            lines=[]
            for paragraph in [q['body']]+[f"{o['ordinal']}) {o['body']}" for o in q['options']]:
                lines+=wrap(paragraph,font,825)+['']
            y=75+len(lines)*31;illustrations=[]
            for a in q['images']:
                if a['role']!='illustration':continue
                with Image.open(ROOT/a['path']) as im:
                    figure=im.convert('RGB');figure.thumbnail((800,500));illustrations.append(figure);y+=figure.height+45
            source_height=sum(im.height+35 for im in fragments)+65
            sheet=Image.new('RGB',(1840,max(y+40,source_height)),(247,248,250));draw=ImageDraw.Draw(sheet)
            draw.text((15,12),f'{key}: Original PDF',font=font,fill='black');draw.text((950,12),'Local record (answer not re-verified)',font=font,fill='black')
            py=65
            for spec,im in zip(row['source_fragments'],fragments):
                draw.text((15,py-27),'PDF page '+str(spec['page']),font=small,fill='black');sheet.paste(im,(5,py));py+=im.height+35;im.close()
            py=75
            for line in lines:draw.text((950,py),line,font=font,fill='black');py+=31
            for figure in illustrations:
                draw.text((950,py),'Stored illustration',font=small,fill='black');py+=28;sheet.paste(figure,(950,py));py+=figure.height+17;figure.close()
            pair=self.evidence/(name+'-pair.png');sheet.save(pair);sheet.close()
            files.append({'kind':'comparison_sheet','path':pair.relative_to(ROOT).as_posix(),'sha256':sha(pair)})
            result={'source_key':key,'bank_sha256':self.identity['bank_sha256'],'pdf_sha256':self.identity['pdf_sha256'],
                    'audit_record_sha256':fingerprint(row),'files':files}
            write_json(manifest,result);return result
    def confirm(self,payload):
        key=payload['source_key'];part=payload['component'];decision=payload['decision'];row=self.records[key]
        if part not in VISUAL_PARTS:raise ValueError('Answers are read-only in the content review tool')
        if decision not in {'verified','needs_review'}:raise ValueError('Unknown visual decision')
        if payload.get('source_identity_checked') is not True or payload.get('all_content_checked') is not True:
            raise ValueError('Explicit review of the full original question span is required')
        reviewer=str(payload.get('reviewer','')).strip();note=str(payload.get('note','')).strip()
        if not reviewer or not note:raise ValueError('Reviewer and a factual review note are required')
        if row['verification'][part]['visual']=='inherited_verified' and decision=='verified':raise ValueError('Existing approvals are preserved; do not duplicate them')
        if part=='category' and decision=='verified':
            if row['heading_category_candidates'] or row['record']['categories']:
                raise ValueError('Heading category scope needs an explicit mapping review; no automatic assignments')
            if payload.get('no_explicit_assignment_found') is not True:raise ValueError('Explicit confirmation of absent category mapping required')
        with self.lock:
            if sha(self.bank_path)!=self.identity['bank_sha256'] or sha(self.pdf_path)!=self.identity['pdf_sha256']:raise ValueError('Review input changed')
            evidence=self.render_evidence(key)
            if evidence['audit_record_sha256']!=fingerprint(row):raise ValueError('Audit record changed')
            manifest=self.evidence/(key.replace(':','-')+'.json')
            event={'id':uuid.uuid4().hex,'source_key':key,'component':part,'decision':decision,'reviewer':reviewer[:200],
                   'note':note[:2500],'created_at':datetime.now(timezone.utc).isoformat(),
                   'bank_sha256':self.identity['bank_sha256'],'pdf_sha256':self.identity['pdf_sha256'],
                   'source_identity_checked':True,'all_content_checked':True,
                   'evidence':{'path':manifest.relative_to(ROOT).as_posix(),'sha256':sha(manifest)},
                   'answer_modified':False,'bank_modified':False}
            write_json(self.events/(event['id']+'.json'),event)
            return event
    def summary(self):
        latest=self.latest();counts={p:sum(e['decision']=='verified' for (k,c),e in latest.items() if c==p) for p in VISUAL_PARTS}
        full=sum(all(visual_state(self.records[k],p,latest.get((k,p))) in {'verified','inherited_verified'} for p in VISUAL_PARTS) for k in self.records)
        return {'total':len(self.records),'new_visual_component_approvals':counts,'fully_content_reviewed':full,
                'new_records_with_visual_reviews':len({k for (k,p),e in latest.items() if e['decision']=='verified'}),
                'explicit_problem_events':sum(e['decision']=='needs_review' for e in latest.values())}


def make_server(store,port):
    html=(Path(__file__).parent/'content_review_ui.html').read_bytes()
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def send(self,data,status=200,kind='application/json; charset=utf-8'):
            body=data if isinstance(data,bytes) else json.dumps(data,ensure_ascii=False).encode()
            self.send_response(status);self.send_header('Content-Type',kind);self.send_header('Content-Length',str(len(body)))
            self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff')
            self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self'; frame-ancestors 'none'")
            self.end_headers()
            try:self.wfile.write(body)
            except (BrokenPipeError,ConnectionResetError,ConnectionAbortedError):pass
        def do_GET(self):
            try:
                url=urlparse(self.path);args={k:v[-1] for k,v in parse_qs(url.query).items()}
                if url.path=='/':return self.send(html,kind='text/html; charset=utf-8')
                if url.path=='/api/meta':
                    latest=store.latest()
                    return self.send({'token':store.token,'stats':store.summary(),'records':[{'source_key':k,'section':r['record']['topic_code'],
                        'flagged':bool(r['issues']),'reviewed':all(visual_state(r,p,latest.get((k,p))) in {'verified','inherited_verified'} for p in ['text','options','images'])} for k,r in store.records.items()]})
                if url.path=='/api/item':
                    key=args['key'];return self.send({'item':store.records[key],'events':{p:store.latest().get((key,p)) for p in VISUAL_PARTS},
                                                    'supporting_images':[{'index':i,'label':im.get('label','Previously reviewed vector context')} for i,im in enumerate(store.supporting_images(key))]})
                if url.path=='/api/support':
                    images=store.supporting_images(args['key']);i=int(args['index'])
                    if i<0 or i>=len(images):raise ValueError('Unknown supporting image')
                    # These known proof images can be PNG or JPEG. Normalize
                    # only the HTTP display stream, preserving source files.
                    with Image.open(ROOT/images[i]['path']) as im:
                        stream=io.BytesIO();im.save(stream,format='PNG')
                    return self.send(stream.getvalue(),kind='image/png')
                if url.path=='/api/evidence':
                    data=store.render_evidence(args['key']);item=next(i for i in data['files'] if i['kind']=='comparison_sheet')
                    return self.send((ROOT/item['path']).read_bytes(),kind='image/png')
                if url.path=='/api/page':
                    key=args['key'];n=int(args['page'])
                    if n not in store.records[key]['record']['source_pages']:raise ValueError('Page is not a source page of this question')
                    with store.lock:
                        source=PDFSource(store.pdf_path)
                        try:stream=io.BytesIO();source.render(n).save(stream,format='PNG')
                        finally:source.close()
                    return self.send(stream.getvalue(),kind='image/png')
                if url.path=='/api/export':return self.send({'stats':store.summary(),'events':list(store.latest().values())})
                return self.send({'error':'Not found'},404)
            except (ValueError,KeyError,OSError,StopIteration,IndexError) as e:return self.send({'error':str(e)},400)
        def do_POST(self):
            if self.headers.get('X-Review-Token')!=store.token:return self.send({'error':'Review token required'},403)
            origin=self.headers.get('Origin');actual=self.server.server_port
            if origin and origin not in {f'http://127.0.0.1:{actual}',f'http://localhost:{actual}'}:return self.send({'error':'Origin mismatch'},403)
            try:
                if self.path!='/api/review':return self.send({'error':'Not found'},404)
                length=int(self.headers.get('Content-Length','0'))
                if not 0<length<=16000:raise ValueError('Invalid request size')
                payload=json.loads(self.rfile.read(length));event=store.confirm(payload)
                return self.send({'event':event,'stats':store.summary()})
            except (ValueError,KeyError,OSError) as e:return self.send({'error':str(e)},400)
    return ThreadingHTTPServer(('127.0.0.1',port),Handler)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--work',default='content-quality-v2');p.add_argument('--port',type=int,default=8766)
    a=p.parse_args();store=ContentStore(local_path(a.work));server=make_server(store,a.port)
    print(f'Content review: http://127.0.0.1:{server.server_port}',flush=True)
    try:server.serve_forever()
    except KeyboardInterrupt:pass
    finally:server.server_close()
