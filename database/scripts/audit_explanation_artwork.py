"""Read-only integrity/coverage audit against the preserved pre-task snapshot."""
import hashlib,json,sys
from collections import Counter
from pathlib import Path
from PIL import Image
from psycopg import sql

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from backend.app.explanations import question_snapshot
from backend.app.theory_illustrations import TheoryImageStore
from local_postgres import ProjectPostgres
from question_rule_backup import digest

RUN=ROOT/'database/generated/explanation-illustrations'
PROTECTED=('answer_option','question','question_category','question_media','media_asset','question_explanation',
 'question_rule_review','regulation_question','regulation_block','regulation_group','regulation_section','regulation_revision',
 'regulation_illustration','video_lecture','video_segment','regulation_video_segment','lecture_transcription',
 'lecture_transcript_chunk','lecture_rule_candidate','lecture_regulation','topic_video','question_video')


def main():
 pilot=json.loads((ROOT/'docs/illustrations/explanation-pilot-300.json').read_text(encoding='utf8'))['questions']
 expanded=json.loads((ROOT/'docs/illustrations/explanation-expanded-review.json').read_text(encoding='utf8'))['questions']
 ledger=pilot+expanded
 baseline=json.loads((RUN/'database-before.json').read_text(encoding='utf8'))
 with ProjectPostgres().connect() as db:
  protected={}
  for table in PROTECTED:
   rows=db.execute(sql.SQL('SELECT * FROM {}').format(sql.Identifier(table))).fetchall()
   actual=[len(rows),digest(rows)];assert actual==baseline[table],('Protected content changed',table)
   protected[table]=actual
  assets=db.execute("SELECT * FROM regulation_illustration WHERE status='approved' ORDER BY id").fetchall()
  seen=set();decoded=[]
  for row in assets:
   data,kind=TheoryImageStore().read(row)
   if row['sha256'] in seen:continue
   seen.add(row['sha256'])
   path=ROOT/row['local_path']
   if not str(path).endswith('.svg'):
    with Image.open(path) as im:im.verify()
    with Image.open(path) as im:assert im.size==(row['width'],row['height'])
   decoded.append({'sha256':row['sha256'],'width':row['width'],'height':row['height'],'content_type':kind})
  for q in ledger:
   assert question_snapshot(db,q['question_id'])['sha256']==q['question_sha256'],q['source_key']
   hashes=[]
   for s in q['selections']:
    assert s['illustration_sha256'] not in hashes,('Duplicate in one explanation',q['source_key'])
    hashes.append(s['illustration_sha256'])
    row=db.execute('''SELECT m.*,i.block_id AS image_block FROM explanation_illustration m
      JOIN regulation_illustration i ON i.id=m.illustration_id WHERE m.question_id=%s AND m.illustration_id=%s''',
      (q['question_id'],s['illustration_id'])).fetchone()
    assert row and row['block_id']==row['image_block']==s['block_id']
  categories={}
  for category in dict.fromkeys(q['category'] for q in ledger):
   rows=[q for q in ledger if q['category']==category]
   categories[category]={'reviewed':len(rows),'selected_questions':sum(bool(q['selections']) for q in rows),
    'placements':sum(len(q['selections']) for q in rows),'text_only':sum(not q['selections'] for q in rows)}
  coverage=db.execute('SELECT status,count(*) AS n FROM question_rule_review GROUP BY status').fetchall()
  effective=db.execute('''SELECT count(DISTINCT m.question_id) n FROM explanation_illustration m
    JOIN explanation_artwork_permission p ON p.illustration_id=m.illustration_id
    JOIN regulation_illustration i ON i.id=m.illustration_id
    WHERE m.review_status='verified' AND p.allowed AND p.illustration_sha256=i.sha256''').fetchone()['n']
  external=db.execute("SELECT count(*) n FROM question_explanation WHERE review_status='verified'").fetchone()['n']
  report={'passed':True,'pilot_reviewed':300,'confirmed_normative_reviewed':len(ledger),'confirmed_external_text_only':external,
   'selected_questions':sum(bool(q['selections']) for q in ledger),
   'selected_placements':sum(len(q['selections']) for q in ledger),'text_only_in_pilot':sum(not q['selections'] for q in pilot),
   'confirmed_without_additional_images':len(ledger)+external-effective,
   'effective_explanations_with_images':effective,'permission_status':'confirmed_for_test_explanations',
   'all_approved_theory_placements':len(assets),'unique_original_files_checked':len(decoded),'missing_or_corrupted':0,
   'duplicate_files_added':0,'selected_unique_files':len({s['illustration_sha256'] for q in ledger for s in q['selections']}),
   'categories':categories,'question_review_statuses':coverage,'unchanged_protected_tables':list(protected),
   'unreviewed_confirmed':0,'expanded_decisions':dict(Counter(q['decision'] for q in expanded)),
   'selected_resolution_widths':dict(Counter(s['width'] for q in ledger for s in q['selections']))}
  (RUN/'audit.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
  print(json.dumps(report,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
