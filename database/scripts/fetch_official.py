"""Download a public HSC document to ignored local storage; preserve provenance."""
import argparse,hashlib,json
from datetime import datetime,timezone
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import Request,urlopen
from import_official import ROOT,write_json


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url',required=True);parser.add_argument('--name',required=True)
    args=parser.parse_args()
    host=urlparse(args.url).hostname or ''
    if urlparse(args.url).scheme!='https' or not (host=='hsc.gov.ua' or host.endswith('.hsc.gov.ua')):
        raise ValueError('Only public HTTPS HSC sources are allowed')
    if Path(args.name).name!=args.name or not args.name.endswith('.pdf'):raise ValueError('Use a simple PDF filename')
    out=ROOT/'database/raw/official-alternatives';out.mkdir(exist_ok=True)
    target=out/args.name
    if target.exists() or target.with_suffix('.source.json').exists():raise ValueError('Download already exists; no overwrite')
    req=Request(args.url,headers={'User-Agent':'Mozilla/5.0 (local academic source verification)'})
    with urlopen(req,timeout=60) as response:
        final=urlparse(response.url).hostname or ''
        if not (final=='hsc.gov.ua' or final.endswith('.hsc.gov.ua')):raise ValueError('Redirect outside official HSC domain')
        data=response.read(65_000_001)
        if len(data)>65_000_000 or not data.startswith(b'%PDF-'):raise ValueError('Unexpected document type/size')
        with target.open('xb') as stream:stream.write(data)
        evidence={'url':args.url,'resolved_url':response.url,'retrieved_at':datetime.now(timezone.utc).isoformat(),
                  'sha256':hashlib.sha256(data).hexdigest(),'bytes':len(data),
                  'content_type':response.headers.get('Content-Type'),'last_modified':response.headers.get('Last-Modified'),
                  'etag':response.headers.get('ETag'),'path':str(target.relative_to(ROOT)).replace('\\','/')}
    write_json(target.with_suffix('.source.json'),evidence)
    print(json.dumps(evidence,ensure_ascii=False))


if __name__=='__main__':main()
