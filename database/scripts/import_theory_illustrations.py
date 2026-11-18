"""Idempotent illustration metadata import for sections 1–34 into the owned local DB.

Unknown rights are links only. No question, rule text or history is written.
An approved local file additionally requires permission and content-review evidence.
"""
import argparse,json,sys,io
from pathlib import Path
from datetime import datetime
from local_postgres import ProjectPostgres
from prepare_theory_illustrations import ROOT,digest
sys.path.insert(0,str(ROOT))
from backend.app.theory_illustrations import TheoryImageStore,safe_source

FIELDS=('code','point_code','title','source_url','context_url','copyright_holder','usage_permission','permission_url','local_path','status','sha256','width','height','body_sha256','review_note','reviewed_at')
def import_catalog(conn,data,*,update_reviewed=False):
    if data.get('format')!='degree-pdr-illustrations/1' or type(data.get('section')) is not int or not 1<=data['section']<=34:raise ValueError('Expected section 1–34 illustration inventory')
    revision=conn.execute("SELECT * FROM regulation_revision WHERE is_current AND document_code='1306-2001-п'").fetchone()
    if not revision or str(revision['edition_date'])!=data['edition_date'] or revision['source_sha256']!=data['source_sha256']:raise ValueError('Normative revision mismatch')
    blocks={b['locator']:b for b in conn.execute('SELECT b.*,regulation_illustration_point_code(b.id) AS illustration_point_code FROM regulation_block b JOIN regulation_section s ON s.id=b.section_id WHERE s.number=%s AND b.revision_id=%s',(data['section'],revision['id']))}
    if not data['items'] or len({r['code'] for r in data['items']})!=len(data['items']):raise ValueError('Empty or duplicate illustration identities')
    ids=[]
    with conn.transaction():
        for row in data['items']:
            b=blocks.get(row['locator'])
            if not b or digest(b['body'])!=row['body_sha256'] or row['point_code']!=b['illustration_point_code']:raise ValueError('Rule binding or source fingerprint mismatch')
            if not safe_source(row['source_url']) or (row.get('permission_url') and not safe_source(row['permission_url'])):raise ValueError('Unsafe source URL')
            if row['status'] not in ('approved','needs_permission','unavailable','conflict'):raise ValueError('Invalid permission status')
            if row['status']=='approved':
                if not row.get('review_note') or not row.get('reviewed_at') or not row.get('usage_permission') or not row.get('copyright_holder'):raise ValueError('Approval requires actual permission and visual evidence')
                image,kind=TheoryImageStore().read(row)
                if kind!='image/svg+xml':
                    from PIL import Image
                    with Image.open(io.BytesIO(image)) as picture:
                        if picture.size!=(row['width'],row['height']):raise ValueError('Image dimensions differ from the original')
                        picture.verify()
            values={k:row.get(k) for k in FIELDS}
            if values['reviewed_at'] is not None:
                values['reviewed_at']=datetime.fromisoformat(values['reviewed_at'])
                if values['reviewed_at'].tzinfo is None:raise ValueError('Review timestamp requires an explicit timezone')
            old=conn.execute('SELECT * FROM regulation_illustration WHERE revision_id=%s AND code=%s',(revision['id'],row['code'])).fetchone()
            if old:
                actual={k:old[k] for k in FIELDS}
                if old['block_id']!=b['id']:raise ValueError('Existing illustration binding differs: '+row['code'])
                if actual!=values:
                    if not update_reviewed:raise ValueError('Existing illustration differs; explicit reviewed update required: '+row['code'])
                    # Binding identities are immutable. Replacements require fresh review,
                    # and the DB trigger requires withdrawal before replacing approval.
                    for key in ('source_url','point_code','body_sha256'):
                        if old[key]!=values[key]:raise ValueError('Cannot change illustration source or binding: '+row['code'])
                    if row['status']=='approved' and old['reviewed_at'] and values['reviewed_at']<=old['reviewed_at']:
                        raise ValueError('Updated approval requires a fresh review: '+row['code'])
                    if old['status']=='approved':
                        conn.execute("UPDATE regulation_illustration SET status='unavailable' WHERE id=%s",(old['id'],))
                    conn.execute('UPDATE regulation_illustration SET '+','.join(k+'=%s' for k in FIELDS)+' WHERE id=%s',
                                 [values[k] for k in FIELDS]+[old['id']])
                ids.append(old['id']);continue
            args=[revision['id'],b['id']]+[values[k] for k in FIELDS]
            result=conn.execute('INSERT INTO regulation_illustration(revision_id,block_id,'+','.join(FIELDS)+') VALUES('+','.join(['%s']*len(args))+') RETURNING id',args).fetchone()
            ids.append(result['id'])
    return ids

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('catalog',type=Path);p.add_argument('--apply',action='store_true');p.add_argument('--update-reviewed',action='store_true',help='Explicitly replace reviewed metadata, retaining existing IDs and rule bindings');a=p.parse_args()
    if not a.catalog.resolve().is_relative_to((ROOT/'database/generated').resolve()):raise ValueError('Keep source inventories outside Git')
    data=json.loads(a.catalog.read_text(encoding='utf8'))
    with ProjectPostgres().connect() as conn:
        conn.execute('SET default_transaction_read_only=off')
        with conn.transaction(force_rollback=not a.apply):ids=import_catalog(conn,data,update_reviewed=a.update_reviewed)
    print(json.dumps({'records':len(ids),'applied':a.apply,'approved':sum(r['status']=='approved' for r in data['items'])}))
if __name__=='__main__':main()
