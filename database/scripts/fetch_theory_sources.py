"""Fetch public source HTML and metadata only, never videos or YouTube captions."""
import argparse,concurrent.futures,gzip,json,re,urllib.parse,urllib.request
from datetime import datetime,timezone
from pathlib import Path
from import_theory import VIDEO_IDS,SOURCE

def fetch(url):
    if urllib.parse.urlsplit(url).hostname not in {'zakon.rada.gov.ua','www.youtube.com'}:raise ValueError('Unexpected source host')
    req=urllib.request.Request(url,headers={'User-Agent':'degree-pdr-ai/0.1 educational local project'})
    with urllib.request.urlopen(req,timeout=25) as response:
        data=response.read(8*1024*1024+1)
    if len(data)>8*1024*1024:raise ValueError('Unexpectedly large metadata document')
    if data[:2]==b'\x1f\x8b':data=gzip.decompress(data)
    return data

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',type=Path,default=Path('database/generated/theory-sources')/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S'))
    a=p.parse_args()
    root=Path(__file__).resolve().parents[2]
    if not a.output.resolve().is_relative_to((root/'database/generated').resolve()):raise ValueError('Source snapshots must stay in ignored database/generated')
    a.output.mkdir(parents=True,exist_ok=False)
    report=[]
    for name,url in [('rules.html',SOURCE),('copyright.html','https://zakon.rada.gov.ua/laws/show/2811-20/print')]:
        data=fetch(url);(a.output/name).write_bytes(data);report.append({'file':name,'url':url,'bytes':len(data)})
    def video(vid):
        result={'id':vid}
        url='https://www.youtube.com/oembed?format=json&url='+urllib.parse.quote('https://www.youtube.com/watch?v='+vid,safe='')
        try:
            data=fetch(url);meta=json.loads(data);(a.output/(vid+'.json')).write_text(json.dumps(meta,ensure_ascii=False,indent=2),encoding='utf8')
            result['title']=meta.get('title')
        except Exception as e:result['oembed_error']=type(e).__name__
        try:
            raw=fetch('https://www.youtube.com/watch?v='+vid);html=raw.decode('utf8')
            m=re.search(r'ytInitialPlayerResponse\s*=\s*',html)
            if not m:raise ValueError('No public player metadata')
            player,_=json.JSONDecoder().raw_decode(html[m.end():])
            data={'id':vid,'videoDetails':player.get('videoDetails',{}),'playabilityStatus':player.get('playabilityStatus',{})}
            # Caption URLs are deliberately neither requested nor retained.
            (a.output/(vid+'-details.json')).write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf8')
            result['details']=True
        except Exception as e:result['details_error']=type(e).__name__
        return result
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:report+=list(pool.map(video,VIDEO_IDS))
    (a.output/'fetch-report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps({'output':str(a.output),'videos':len(VIDEO_IDS),'captions_requested':False}))

if __name__=='__main__':main()
