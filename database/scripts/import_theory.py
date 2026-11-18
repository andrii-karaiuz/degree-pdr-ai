"""Import a checksum-bound official Rada print document and public YouTube metadata.

No question, answer, category or learning-history row is updated by this tool.
Download evidence separately; this parser never substitutes a third-party law.
"""
import argparse,hashlib,json,re
from datetime import datetime,timezone
from pathlib import Path
from bs4 import BeautifulSoup
from psycopg.types.json import Jsonb
from local_postgres import ProjectPostgres

VIDEO_IDS=['C2BBKodAOFw','nzcp6-asEsE','1HfA9xoKsVE','aa6Pmj6Lnss','4n0C-D6cSfQ','B5EIYGHOIHw','AuScGp-de0A','iWli9Iwd9SQ','YULfWHqTo_U','i4uReojV6OM','rNwoH7R0m2I','jiN_gq0SJmY','S6PG8fLn7lM']
SOURCE='https://zakon.rada.gov.ua/laws/show/1306-2001-%D0%BF/print'
RIGHTS='Стаття 8, пункт 3 Закону № 2811-IX: офіційні акти не є об’єктами авторського права. Це не дозвіл на копіювання чужих коментарів чи ілюстрацій.'
PUBLICATION='Пункт 2 постанови № 1306 містить вимогу погодження видань ПДР і навчальних посібників. Потребу погодження застосунку слід з’ясувати до публікації.'
def norm(text):return ' '.join(text.split())

def parse_rules(raw):
 soup=BeautifulSoup(raw.decode('utf8'),'html.parser');article=soup.select_one('#article')
 if article is None:raise ValueError('Missing official article')
 full=article.get_text(' ',strip=True)
 edition=re.search(r'Редакція від\s+(\d{2}\.\d{2}\.\d{4})',soup.get_text(' ',strip=True))
 if not edition:raise ValueError('Official revision date missing')
 # This import is specifically the main 1–34 text, before the graphic appendices.
 container=next(p.parent for p in article.select('p') if norm(p.get_text()).startswith('1. ЗАГАЛЬНІ ПОЛОЖЕННЯ'))
 sections=[];section=None;group=None;started=False;captured=[]
 for node in container.find_all(['p','table']):
  if node.find_parent('table') is not None:continue
  text=norm(node.get_text(' ',strip=True))
  if not text:continue
  if started and node.name=='table' and text.startswith('Додаток 1'):break
  heading=re.match(r'^(\d{1,2})\.\s+(.+)$',text) if 'rvps7' in node.get('class',[]) else None
  if heading and heading[2].upper()==heading[2] and 1<=int(heading[1])<=34:
   number=int(heading[1])
   if not started and number!=1:continue
   if number!=len(sections)+1:raise ValueError(f'Unexpected section ordering: {number} after {len(sections)}')
   section={'number':number,'title':heading[2],'groups':[],'blocks':[]};sections.append(section)
   started=True;group=None;continue
  if not started:continue
  kind='paragraph';number=None
  g=re.match(r'^(\d)\.\s+(.+)$',text) if section['number'] in (33,34) and 'rvps12' in node.get('class',[]) else None
  if g:
   group=f"{section['number']}.{g[1]}";section['groups'].append({'code':group,'title':g[2]});kind='group'
  elif node.name=='table':kind='table'
  elif text.startswith('{'):kind='editorial'
  else:
   label=re.match(r'^(\d+\.\d+(?:\.\d+)*)(?=[\s.,:;\-])',text)
   letter=re.match(r'^([а-яіїєґ]\))',text)
   if label:number=label[1];kind='clause'
   elif letter:number=letter[1]
  anchor=node.find('a',attrs={'name':True})
  if anchor is None and node.name=='table':anchor=node.parent.find('a',attrs={'name':True},recursive=False)
  anchor=anchor['name'] if anchor else None
  position=len(section['blocks'])+1
  locator=anchor or f"s{section['number']}-p{position}"
  cells=None
  if kind=='table':
   cells=[[{'text':norm(cell.get_text(' ',strip=True)),'colspan':int(cell.get('colspan',1)),
       'rowspan':int(cell.get('rowspan',1))} for cell in row.find_all(['td','th'],recursive=False)]
       for row in node.find_all('tr')]
  section['blocks'].append({'position':position,'locator':locator,'source_anchor':anchor,
       'number':number,'group_code':group,'kind':kind,'body':text,'cells':cells})
  captured.append(text)
 if [s['number'] for s in sections]!=list(range(1,35)):raise ValueError('Incomplete 34-section document')
 if [g['code'] for g in sections[32]['groups']]!=[f'33.{n}' for n in range(1,8)]:raise ValueError('Missing sign groups')
 if [g['code'] for g in sections[33]['groups']]!=['34.1','34.2']:raise ValueError('Missing marking groups')
 locators=[b['locator'] for s in sections for b in s['blocks']]
 if len(locators)!=len(set(locators)):raise ValueError('Duplicate source anchors')
 return {'edition_date':datetime.strptime(edition[1],'%d.%m.%Y').date().isoformat(),
   'source_url':SOURCE,'source_sha256':hashlib.sha256(raw).hexdigest(),'sections':sections}

def video_metadata(folder,vid):
 path=folder/(vid+'.json');detail_path=folder/(vid+'-details.json')
 meta=json.loads(path.read_text(encoding='utf8')) if path.exists() else {}
 detail=json.loads(detail_path.read_text(encoding='utf8')) if detail_path.exists() else {}
 title=meta.get('title') or f'Відеолекція {vid}'
 actual=detail.get('videoDetails',{})
 if actual and actual.get('videoId')!=vid:raise ValueError('YouTube identity mismatch')
 duration=int(actual['lengthSeconds']) if actual.get('lengthSeconds') else None
 mapping=[]
 # Only explicit chapter lists in the author's title; never infer from list position.
 match=re.search(r'Розділ(?:и)?\s+([\d.,\s]+)$',title)
 if match:
  mapping=[x.strip() for x in match[1].split(',') if x.strip()]
  if any(not re.fullmatch(r'(?:[1-9]|[12]\d|3[0-4])(?:\.[1-7])?',x) for x in mapping):raise ValueError('Invalid title chapter list')
 playable=detail.get('playabilityStatus',{}).get('playableInEmbed')
 return {'youtube_id':vid,'title':title,'description':actual.get('shortDescription',''),
  'duration_seconds':duration,'thumbnail_url':meta.get('thumbnail_url') or f'https://i.ytimg.com/vi/{vid}/hqdefault.jpg',
  'metadata_status':'youtube' if meta else 'needs_review','embedding_status':'allowed' if playable is True else 'blocked' if playable is False else 'unknown',
  'mapping':mapping,'metadata_evidence':{'source_url':f'https://www.youtube.com/watch?v={vid}',
  'oembed_url':'https://www.youtube.com/oembed','title':meta.get('title'),'mapping_basis':'author_title' if mapping else 'needs_review',
  'description_available':bool(actual.get('shortDescription')),'caption_text_available':False}}

def import_document(conn,document,videos):
 with conn.transaction():
  conn.execute("SELECT pg_advisory_xact_lock(hashtextextended('degree-pdr-theory',0))")
  old=conn.execute("SELECT * FROM regulation_revision WHERE document_code='1306-2001-п' AND edition_date=%s",(document['edition_date'],)).fetchone()
  if old and old['source_sha256']!=document['source_sha256']:raise ValueError('Revision source changed; reconcile explicitly')
  if not old:
   conn.execute("UPDATE regulation_revision SET is_current=false WHERE document_code='1306-2001-п'")
   old=conn.execute('''INSERT INTO regulation_revision(document_code,edition_date,source_url,source_sha256,retrieved_at,rights_note,publication_note,is_current)
      VALUES('1306-2001-п',%s,%s,%s,clock_timestamp(),%s,%s,true) RETURNING *''',(document['edition_date'],SOURCE,document['source_sha256'],RIGHTS,PUBLICATION)).fetchone()
  rid=old['id'];ids={}
  for section in document['sections']:
   n=section['number']
   if conn.execute('SELECT 1 FROM regulation_section WHERE revision_id=%s AND number=%s',(rid,n)).fetchone():
    # A matching source digest is insufficient if a prepared payload was edited.
    existing=conn.execute('SELECT * FROM regulation_section WHERE revision_id=%s AND number=%s',(rid,n)).fetchone()
    if existing['title']!=section['title']:raise ValueError('Existing section differs')
    sid=existing['id']
   else:sid=conn.execute('INSERT INTO regulation_section(revision_id,number,title) VALUES(%s,%s,%s) RETURNING id',(rid,n,section['title'])).fetchone()['id']
   ids[n]=sid
   for g in section['groups']:
    conn.execute('INSERT INTO regulation_group(section_id,code,title) VALUES(%s,%s,%s) ON CONFLICT DO NOTHING',(sid,g['code'],g['title']))
   for b in section['blocks']:
    saved=conn.execute('SELECT position,locator,source_anchor,number,group_code,kind,body,cells FROM regulation_block WHERE revision_id=%s AND locator=%s',(rid,b['locator'])).fetchone()
    if saved:
     if dict(saved)!=b:raise ValueError('Existing normative block differs')
    else:conn.execute('''INSERT INTO regulation_block(revision_id,section_id,position,locator,source_anchor,number,group_code,kind,body,cells)
       VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)''',(rid,sid,*[b[k] for k in ['position','locator','source_anchor','number','group_code','kind','body']],Jsonb(b['cells']) if b['cells'] is not None else None))
  for v in videos:
   existing=conn.execute('SELECT * FROM video_lecture WHERE youtube_id=%s',(v['youtube_id'],)).fetchone()
   if existing:
    for key in ['title','description','duration_seconds','thumbnail_url','metadata_status','embedding_status','metadata_evidence']:
     if existing[key]!=v[key]:raise ValueError('Saved lecture metadata differs; review before updating')
    vid=existing['id']
   else:vid=conn.execute('''INSERT INTO video_lecture(youtube_id,title,description,duration_seconds,thumbnail_url,metadata_status,embedding_status,metadata_evidence,checked_at)
       VALUES(%s,%s,%s,%s,%s,%s,%s,%s,clock_timestamp()) RETURNING id''',(*[v[k] for k in ['youtube_id','title','description','duration_seconds','thumbnail_url','metadata_status','embedding_status']],Jsonb(v['metadata_evidence']))).fetchone()['id']
   for code in v['mapping']:
    n=int(code.split('.')[0]);group=code if '.' in code else ''
    if group and not conn.execute('SELECT 1 FROM regulation_group WHERE section_id=%s AND code=%s',(ids[n],group)).fetchone():raise ValueError('Unknown group in lecture title')
    conn.execute('''INSERT INTO lecture_regulation(video_id,section_id,group_code,status,evidence)
       VALUES(%s,%s,%s,'declared_title',%s) ON CONFLICT DO NOTHING''',(vid,ids[n],group,Jsonb({'title':v['title'],'source_url':v['metadata_evidence']['source_url']})))
  return {'revision':document['edition_date'],'sections':34,'blocks':sum(len(s['blocks']) for s in document['sections']),'videos':len(videos)}

def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--folder',type=Path,default=Path('database/generated/theory'));p.add_argument('--apply',action='store_true');args=p.parse_args()
 document=parse_rules((args.folder/'rules.html').read_bytes());videos=[video_metadata(args.folder,v) for v in VIDEO_IDS]
 (args.folder/'prepared.json').write_text(json.dumps({'document':document,'videos':videos},ensure_ascii=False,indent=2),encoding='utf8')
 with ProjectPostgres().connect() as conn:
  conn.execute('SET default_transaction_read_only=off')
  with conn.transaction(force_rollback=not args.apply):result=import_document(conn,document,videos)
 print(json.dumps({'applied':args.apply,**result}))

if __name__=='__main__':main()
