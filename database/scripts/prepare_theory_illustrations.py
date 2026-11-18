"""Inventory existing chapter-1 illustrations without copying third-party artwork.

Reads a local public-page snapshot. Only explicit local permission AND visual-review
evidence can enable an existing image. No image generation or arbitrary fetching.
"""
import argparse,hashlib,json,re
from pathlib import Path
from urllib.parse import urljoin,urlsplit
from bs4 import BeautifulSoup

ROOT=Path(__file__).resolve().parents[2]
PAGE='https://green-way.com.ua/uk/dovidniki/pdr/rozdil-1'
TERMS='https://green-way.com.ua/uk/test-pdd/article/subscriber_agreement'
def norm(s):return ' '.join(s.casefold().replace('’',"'").replace('ʼ',"'").replace('\u00ad','').split())
def digest(body):return hashlib.sha256(body.encode('utf8')).hexdigest()
def term(body):
    return re.split(r'\s+[-–—]\s+',body,maxsplit=1)[0]

def inventory(html,blocks):
    soup=BeautifulSoup(html,'html.parser');rows=[];seen=set()
    definitions=[b for b in blocks if b['kind']!='editorial' and not b['number'] and re.search(r'\s+[-–—]\s+',b['body'])]
    for image in soup.select('img'):
        raw=image.get('data-src') or image.get('src','')
        if '/books/pdd-ukr/razdel1/' not in raw:continue
        url=urljoin(PAGE,raw)
        if url in seen:raise ValueError('Duplicate chapter illustration URL')
        seen.add(url);p=image.find_parent('div',class_='paragraph')
        if p is None:raise ValueError('Image has no rule paragraph')
        text=p.find('div',class_='text',recursive=False)
        if text is None:raise ValueError('Image has no normative source context')
        body=text.get_text(' ',strip=True);label=re.match(r'^(1\.\d+)\b',body)
        if label:
            matches=[b for b in blocks if b['number']==label[1]]
        else:
            # Longest complete term wins; never infer from a misleading filename.
            matches=[b for b in definitions if re.match(r'^'+re.escape(norm(term(b['body'])))+r'\s*[-–—]',norm(body))]
        if len(matches)!=1:raise ValueError('Cannot uniquely bind image to official rule: '+body[:90])
        b=matches[0];name=b['number'] or term(b['body'])
        sizes=re.search(r'aspect-ratio:\s*(\d+)\s*/\s*(\d+)',image.get('style',''))
        rows.append({'code':'gw-'+Path(urlsplit(url).path).stem,'point_code':b['number'] or '1.10',
            'term':None if b['number'] else name,'locator':b['locator'],'body_sha256':digest(b['body']),
            'title':name,'source_url':url,'context_url':PAGE+'#'+p['id'],
            'copyright_holder':'Не встановлено; публікатор — Green-Way. На оглянутих схемах є позначення monolith.in.ua.',
            'usage_permission':'Дозволу на перенесення немає; умови сайту забороняють копіювання матеріалів.',
            'permission_url':TERMS,'local_path':None,'status':'needs_permission',
            'availability':'listed_on_public_page','declared_width':int(sizes[1]) if sizes else None,
            'declared_height':int(sizes[2]) if sizes else None})
    if not rows:raise ValueError('No chapter-1 images found')
    return rows

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--sources',type=Path,default=ROOT/'database/generated/theory-illustrations/section-1');a=p.parse_args()
    root=a.sources.resolve()
    if not root.is_relative_to((ROOT/'database/generated').resolve()):raise ValueError('Snapshots must stay outside Git')
    blocks=json.loads((root/'source-blocks.json').read_text(encoding='utf8'))
    rows=inventory((root/'greenway.html').read_text(encoding='utf8'),blocks)
    data={'format':'degree-pdr-illustrations/1','section':1,'edition_date':blocks[0]['edition_date'],'source_sha256':blocks[0]['source_sha256'],'items':rows}
    # Re-inventory must not overwrite a finalized catalogue with reviewed assets.
    (root/'source-inventory.json').write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    print(json.dumps({'images':len(rows),'rule_blocks':len({r['locator'] for r in rows}),'all_need_permission':all(r['status']=='needs_permission' for r in rows)},ensure_ascii=False))
if __name__=='__main__':main()
