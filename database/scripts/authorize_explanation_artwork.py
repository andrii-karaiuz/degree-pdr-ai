"""Apply the user's explicit 14.11.2026 confirmation to existing approved files.

Creates no selections and changes no artwork, questions or normative text.
The permission manifest is a fixed, auditable list of IDs and SHA-256 hashes.
"""
import json
from pathlib import Path
from local_postgres import ProjectPostgres

ROOT=Path(__file__).resolve().parents[2]
MANIFEST=ROOT/'docs/illustrations/explanation-permission-files.json'
EVIDENCE='User confirmation 14.11.2026: "так, все узгоджено" in reply to the explicit question about test explanations; docs/illustrations/explanation-use-permission.md. Existing approved theory artwork only, authorship and watermarks preserved.'


def main():
 with ProjectPostgres().connect() as db:
  if not MANIFEST.exists():
   rows=db.execute("SELECT id,sha256 FROM regulation_illustration WHERE status='approved' ORDER BY id").fetchall()
   MANIFEST.write_text(json.dumps({'scope':'test_explanations','evidence_document':'explanation-use-permission.md',
    'user_confirmation_date':'2026-11-14','files':rows},ensure_ascii=False,indent=2)+'\n',encoding='utf8')
  permission=json.loads(MANIFEST.read_text(encoding='utf8'))
  assert permission['scope']=='test_explanations' and permission['user_confirmation_date']=='2026-11-14'
  with db.transaction():
   for row in permission['files']:
    current=db.execute('SELECT status,sha256 FROM regulation_illustration WHERE id=%s',(row['id'],)).fetchone()
    if not current or current['status']!='approved' or current['sha256']!=row['sha256']:raise ValueError(('Permission manifest stale',row['id']))
    db.execute('''INSERT INTO explanation_artwork_permission(illustration_id,allowed,usage_scope,illustration_sha256,evidence)
     VALUES(%s,true,'test_explanations',%s,%s) ON CONFLICT(illustration_id) DO UPDATE SET
     allowed=excluded.allowed,illustration_sha256=excluded.illustration_sha256,evidence=excluded.evidence''',(row['id'],row['sha256'],EVIDENCE))
  print('Confirmed existing artwork permissions:',len(permission['files']))
 for name in ['explanation-pilot-300.json','explanation-expanded-review.json']:
  path=ROOT/'docs/illustrations'/name
  if not path.exists():continue
  ledger=json.loads(path.read_text(encoding='utf8'));ledger['permission_status']='confirmed_for_test_explanations'
  for q in ledger['questions']:
   if q['decision']=='selected_pending_permission':q['decision']='selected'
  path.write_text(json.dumps(ledger,ensure_ascii=False,indent=2)+'\n',encoding='utf8')


if __name__=='__main__':main()
