"""Validate/import explicit editor choices. Dry-run by default; no auto-approval.

--migrate: install collections only, with backup; adds no editorial candidates.
FILE: validate an approved export. FILE --apply: back up then import atomically.
"""
import argparse,json,sys
from datetime import datetime,timezone
from pathlib import Path
from psycopg.types.json import Jsonb

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'database/scripts'))
from local_postgres import ProjectPostgres
from review_publication import canonical,sha,write,fingerprints
from import_remaining_explanations import backup
from backend.app.explanations import question_snapshot,text_sha

MIGRATION=ROOT/'database/migrations/035_editorial_question_collections.sql'
MIGRATIONS=(MIGRATION,ROOT/'database/migrations/036_bounded_school_collection.sql',ROOT/'database/migrations/037_linked_question_hundreds.sql')
BANK=ROOT/'database/review-ui/ranking-selection/bank.json'
SCREENSHOT_ARCHIVE=Path('C:/Study/Proga/karaiuz/скрин.rar')
OUT=ROOT/'database/generated/editorial-ranking'


def migrate(c):
    changed=False
    for migration in MIGRATIONS:
        done=c.execute('SELECT sha256 FROM bank_schema_migration WHERE name=%s',(migration.name,)).fetchone()
        if done:
            if done['sha256']!=sha(migration):raise ValueError('Applied migration checksum differs: '+migration.name)
            continue
        text=migration.read_text(encoding='utf8').strip()
        assert text.startswith('BEGIN;') and text.endswith('COMMIT;')
        c.execute(text[len('BEGIN;'):-len('COMMIT;')])
        c.execute('INSERT INTO bank_schema_migration(name,sha256) VALUES(%s,%s)',(migration.name,sha(migration)))
        changed=True
    return changed


def validate(c,path,bank_path=BANK):
    envelope=json.loads(path.read_text(encoding='utf-8-sig'));p=envelope.get('payload',{})
    if envelope.get('format')!='pdr-ranking-editorial/1' or envelope.get('sha256')!=text_sha(canonical(p)):
        raise ValueError('Export format/checksum is invalid')
    if p.get('mode')!='approved':raise ValueError('A draft is not an approved selection')
    bank=json.loads(bank_path.read_text(encoding='utf8'));basis={k:v for k,v in bank.items() if k!='manifest_id'}
    if text_sha(canonical(basis))!=bank['manifest_id'] or p.get('bank_manifest_id')!=bank['manifest_id']:
        raise ValueError('Bank manifest differs; rebuild/review against the correct bank')
    if p.get('baseline_main_sha256')!=bank['baseline_main_sha256'] or p.get('required_main')!=bank['required_main']:
        raise ValueError('Initial main selection/capacity differs')
    if not isinstance(p.get('candidate_file'),dict) or not isinstance(p['candidate_file'].get('name'),str):
        raise ValueError('Candidate source file missing')
    import re
    if not re.fullmatch('[a-f0-9]{64}',str(p['candidate_file'].get('sha256',''))):raise ValueError('Candidate file hash missing')
    rows=p.get('candidates');decisions=p.get('decisions')
    if not isinstance(rows,list) or not isinstance(decisions,list) or len(rows)!=len(decisions) or not 0<len(rows)<=2332:
        raise ValueError('Invalid candidate/decision counts')
    if p.get('issues') or p.get('excluded'):raise ValueError('Approved export must not include unresolved candidates')
    current_archive_sha=sha(SCREENSHOT_ARCHIVE) if SCREENSHOT_ARCHIVE.is_file() else None
    main={r['question_id'] for r in bank['baseline_main']};known={q['id']:q for q in bank['questions']}
    seen=set();records=[]
    for row in rows:
        qid=row.get('question_id');cid=row.get('id')
        if type(qid) is not int or qid in seen or qid in main or qid not in known or known[qid]['existing_main'] or cid!=str(qid):
            raise ValueError('Unknown, repeated or already-main question ID')
        seen.add(qid);q=question_snapshot(c,qid)
        if row.get('source_key')!=q['source_key'] or row.get('question_sha256')!=q['sha256'] or known[qid]['question_sha256']!=q['sha256']:
            raise ValueError('Stale/mismatched bank snapshot: '+q['source_key'])
        selected=[d for d in decisions if d.get('candidate_id')==cid]
        if len(selected)!=1 or selected[0].get('decision') not in ('main','author'):
            raise ValueError('Only explicit main/author approvals may be published')
        d=selected[0]
        try:date=datetime.fromisoformat(d['updated_at'].replace('Z','+00:00'))
        except (TypeError,ValueError,KeyError):raise ValueError('Approval timestamp missing/invalid')
        if date.tzinfo is None:raise ValueError('Approval timestamp has no timezone')
        if row.get('mapping_method') not in ('explicit_identifier','exact_text_and_options','reviewed_screenshot','reviewed_video_frame'):
            raise ValueError('Unresolved mapping cannot be approved')
        sources=row.get('sources')
        if not isinstance(sources,list) or not sources or any(s.get('file_sha256')!=p['candidate_file']['sha256'] or s.get('file')!=p['candidate_file']['name']
            or type(s.get('row')) is not int or s['row']<1 for s in sources):
            raise ValueError('Candidate provenance missing or inconsistent')
        if row['mapping_method'] in ('reviewed_screenshot','reviewed_video_frame'):
            for source in sources:
                proof=source.get('mapping_review',{})
                if source.get('youtube_id'):
                    video=source['youtube_id'];path=source.get('frame_path','')
                    if not re.fullmatch('[A-Za-z0-9_-]{11}',video) or not re.fullmatch(r'\.\./\.\./generated/hardest-questions/'+re.escape(video)+r'/frames/frame-\d{5}\.jpg',path):
                        raise ValueError('Unsafe video frame source')
                    image=(bank_path.parent/path).resolve()
                    if not image.is_relative_to((ROOT/'database/generated/hardest-questions').resolve()) or not image.is_file() or sha(image)!=source.get('frame_sha256'):
                        raise ValueError('Video frame missing or changed')
                    if type(source.get('start_seconds')) not in (int,float) or not 0<=source['start_seconds']<24*3600:
                        raise ValueError('Invalid frame timestamp')
                    if proof.get('status')!='verified' or proof.get('method')!='frame_text_and_bank_image_review' or proof.get('question_sha256')!=q['sha256']:
                        raise ValueError('Invalid video mapping proof')
                    if any(proof.get(k) is not True for k in ('question_text_checked','bank_record_checked','image_checked')) or proof.get('independent_expert_review') is not False:
                        raise ValueError('Video matching is not expert approval')
                    continue
                path=source.get('screenshot_path','')
                if not isinstance(path,str) or not re.fullmatch(r'\.\./\.\./generated/ranking-screens/\d{8}/source/IMG_[A-Za-z0-9_ ()-]+\.(?:jpg|png)',path,re.I):
                    raise ValueError('Unsafe or missing screenshot source path')
                image=(bank_path.parent/path).resolve()
                if not image.is_relative_to((ROOT/'database/generated/ranking-screens').resolve()) or not image.is_file() or sha(image)!=source.get('screenshot_sha256'):
                    raise ValueError('Source screenshot missing or changed')
                if not re.fullmatch('[a-f0-9]{64}',str(source.get('archive_sha256',''))) or source.get('archive_sha256')!=current_archive_sha or not isinstance(proof,dict) or proof.get('status')!='verified' or proof.get('method') not in ('text_options_and_visual_image_review','bank_text_and_full_record_with_visual_source') or proof.get('question_sha256')!=q['sha256']:
                    raise ValueError('Invalid screenshot mapping proof')
                if proof.get('method')=='bank_text_and_full_record_with_visual_source' and proof.get('bank_record_checked') is not True:
                    raise ValueError('Complete bank record was not checked')
                if any(proof.get(field) is not True for field in ('question_text_checked','all_options_checked','image_checked')) or proof.get('independent_expert_review') is not False:
                    raise ValueError('Screenshot matching is not independent expert approval')
        records.append({'question_id':qid,'source_key':q['source_key'],'question_sha256':q['sha256'],
            'collection':d['decision'],'approved_at':date,'evidence':{'candidate':row,'decision':d,
                'source_kind':'editorial_addition','independent_expert_review':False,'approval_kind':'explicit_editor_export'}})
    if sum(r['collection']=='main' for r in records)!=bank['required_main']:raise ValueError('All available main slots must be filled exactly')
    return {'sha256':envelope['sha256'],'bank_manifest_id':bank['manifest_id'],'payload':p,'records':records,'baseline':bank['baseline_main']}


def apply(c,bundle):
    """Caller owns transaction, backup and explicit --apply. No learner writes."""
    c.execute('SELECT pg_advisory_xact_lock(173742134)')
    prior=c.execute('SELECT * FROM hardest_editorial_import WHERE export_sha256=%s',(bundle['sha256'],)).fetchone()
    if prior:
        if prior['approved_payload']!=bundle['payload']:raise ValueError('Existing import payload differs')
        return {'unchanged':len(bundle['records']),'inserted':0}
    current=c.execute('SELECT question_id,initial_rank,initial_score,question_sha256 FROM hardest_question_seed ORDER BY initial_rank').fetchall()
    current+=c.execute("SELECT question_id,initial_rank,initial_score,question_sha256 FROM hardest_editorial_member WHERE collection='main' ORDER BY initial_rank").fetchall()
    if current!=bundle['baseline']:raise ValueError('Main list changed since review; no automatic reassignment')
    for r in bundle['records']:
        if question_snapshot(c,r['question_id'])['sha256']!=r['question_sha256']:raise ValueError('Bank changed during import')
        if c.execute('SELECT 1 FROM hardest_editorial_member WHERE question_id=%s',(r['question_id'],)).fetchone():
            raise ValueError('Question already has an editorial decision; preserve existing approval')
        if c.execute("SELECT 1 FROM hardest_collection_state WHERE question_id=%s AND collection='main'",(r['question_id'],)).fetchone():
            raise ValueError('Question entered the current top since review; refresh the candidate list')
    c.execute('INSERT INTO hardest_editorial_import(export_sha256,bank_manifest_id,approved_payload) VALUES(%s,%s,%s)',
        (bundle['sha256'],bundle['bank_manifest_id'],Jsonb(bundle['payload'])))
    rank=max((r['initial_rank'] for r in current),default=0)
    for r in bundle['records']:
        is_main=r['collection']=='main'
        if is_main:rank+=1
        # Existing 80 priors remain byte-identical. Editorial additions start
        # from the established unseeded baseline (20), never fake video ranks.
        c.execute('''INSERT INTO hardest_editorial_member(question_id,collection,initial_rank,initial_score,
            question_sha256,approval_export_sha256,evidence,approved_at) VALUES(%s,%s,%s,%s,%s,%s,%s,%s)''',
            (r['question_id'],r['collection'],rank if is_main else None,20 if is_main else None,
             r['question_sha256'],bundle['sha256'],Jsonb(r['evidence']),r['approved_at']))
    # Scores/statistics are already tracked across all 2,332 questions. Changing
    # an editorial membership neither recalculates nor resets these numbers.
    c.execute("SELECT sync_hardest_collections('editorial_import')")
    return {'inserted':len(bundle['records']),'unchanged':0,
        'main':sum(r['collection']=='main' for r in bundle['records']),
        'author':sum(r['collection']=='author' for r in bundle['records'])}


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('file',type=Path,nargs='?')
    parser.add_argument('--apply',action='store_true');parser.add_argument('--migrate',action='store_true');args=parser.parse_args()
    if not args.file and not args.migrate:parser.error('Provide approved JSON, or --migrate for schema only')
    if args.file and args.migrate:parser.error('Migrate separately before validating/importing decisions')
    db=ProjectPostgres()
    with db.connect() as c:
        bundle=validate(c,args.file) if args.file else None
        if args.migrate or args.apply:
            stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ');folder=OUT/'backups'/stamp
            backup(args.file or BANK,folder)
            before=fingerprints(c)
            with c.transaction():
                migrated=migrate(c)
                result=apply(c,bundle) if bundle else {'schema_installed':migrated,'editorial_candidates_added':0}
            after=fingerprints(c)
            changed=[t for t in before if before[t]!=after[t]]
            protected=[t for t in changed if t not in ('bank_schema_migration','hardest_editorial_import','hardest_editorial_member','hardest_collection_state','hardest_collection_event')]
            write(folder/'result.json',{'result':result,'existing_tables_changed':changed,'unexpected_changes':protected,
                'new_tables':[t for t in after if t not in before]})
            print(json.dumps({'result':result,'backup':str(folder),'unexpected_changes':protected},ensure_ascii=False,indent=2))
        else:print(json.dumps({'validation':'ready','main':sum(r['collection']=='main' for r in bundle['records']),
            'author':sum(r['collection']=='author' for r in bundle['records']),'database_writes':0},ensure_ascii=False))
