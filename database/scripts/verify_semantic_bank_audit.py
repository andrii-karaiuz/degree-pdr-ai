"""Verify evidence/active artifacts; optional PostgreSQL reads never mutate data."""
import argparse
import collections
import hashlib
import json
from pathlib import Path

from PIL import Image
from audit_answer_keys import ROOT, OUT, BANK
from category_postgres_importer import validate_bundle
from report_full_semantic_audit import validate_coverage
from semantic_bank_audit import WORK, sources
from transcribe_video_pilot import atomic_json


def read(path):
    return json.loads(path.read_text(encoding='utf8'))


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify(postgres=False):
    bank, before, _, _, _ = sources()
    records = bank['records']; decisions = read(WORK/'decisions.json')
    result = {'question_count': len(records), 'individual_decision_count': len(decisions),
              'classification_counts': validate_coverage(records, decisions),
              'postgres_writes': 0, 'personal_progress_writes': 0}
    bundle = read(BANK/'import-bundle.json')
    validate_bundle(bundle)
    result['current_import_bundle_valid'] = True
    result['bundle_records'] = len(bundle['records'])
    expected = {q['source_key']: q for q in records}
    result['bundle_payloads_equal_current_bank'] = all(r['payload'] == expected[r['source_key']] for r in bundle['records'])
    assert result['bundle_payloads_equal_current_bank']
    assets = {}; conflicts=[]; figures=0
    for q in records:
        figures += any(i['role']=='illustration' for i in q['images'])
        for im in q['images']:
            if im['path'] in assets and assets[im['path']]['sha256'] != im['sha256']:
                conflicts.append(im['path'])
            assets[im['path']]=im
    failures=[]
    for name, im in assets.items():
        try:
            path=ROOT/name
            assert sha(path)==im['sha256'], 'checksum mismatch'
            with Image.open(path) as image: image.verify()
        except Exception as error: failures.append({'path':name,'error':str(error)})
    result.update(illustrated_questions=figures, unique_asset_paths=len(assets),
                  asset_failures=failures, inconsistent_asset_references=conflicts)
    assert not failures and not conflicts
    duplicate_groups=collections.defaultdict(list)
    for q in records:
        signature=(q['body'], tuple(o['body'] for o in q['options']),
                   tuple(sorted(i['sha256'] for i in q['images'] if i['role']=='illustration')))
        duplicate_groups[signature].append(q)
    result['identical_question_conflicting_key_groups']=[
        [q['source_key'] for q in group] for group in duplicate_groups.values()
        if len({q['correct_ordinal'] for q in group})>1]
    assert not result['identical_question_conflicting_key_groups']
    legacy=read(ROOT/bank['quality_release']['evidence_manifest']['path'])
    result['historical_quality_manifest_current_code_mismatches']=[
        {'path':name,'expected':digest,'actual':sha(ROOT/name)}
        for name,digest in legacy['files'].items() if sha(ROOT/name)!=digest]
    source_manifest=[]
    for path in sorted((WORK/'sources').glob('*')):
        if path.suffix not in ('.txt','.html','.pdf'):continue
        text=path.read_text(encoding='utf8',errors='replace') if path.suffix=='.txt' else ''
        marker=text.rfind('Редакція від')
        source_manifest.append({'path':path.relative_to(ROOT).as_posix(),'bytes':path.stat().st_size,
            'sha256':sha(path),'edition_excerpt':text[marker:marker+100] if marker>=0 else None,
            'historical_response_not_used_as_current':path.name.startswith('kupap-part2') or path.name.startswith('electric-passenger')})
    atomic_json(WORK/'sources/manifest.json',source_manifest)
    if postgres:
        from local_postgres import ProjectPostgres
        with ProjectPostgres().connect() as connection, connection.transaction():
            connection.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
            current_questions=connection.execute('SELECT * FROM question ORDER BY id').fetchall()
            current_answers=connection.execute('SELECT * FROM answer_option ORDER BY question_id,ordinal').fetchall()
            current_staging=connection.execute('SELECT source_key,payload FROM bank_record_review ORDER BY source_key').fetchall()
            history=connection.execute("SELECT count(*) AS count,md5(coalesce(string_agg(h,'' ORDER BY h),'')) AS digest FROM (SELECT md5(row_to_json(t)::text) h FROM learning_attempt t WHERE question_id=1359) a").fetchone()
            trigger=connection.execute("SELECT tgenabled FROM pg_trigger WHERE tgname='immutable_option' AND tgrelid='answer_option'::regclass").fetchone()
        # Convert datetime/Decimal in the same way as the original snapshot.
        current_questions=json.loads(json.dumps(current_questions,default=str))
        current_answers=json.loads(json.dumps(current_answers,default=str))
        old_questions={q['id']:q for q in before['question']}
        old_answers={(q['question_id'],q['ordinal']):q for q in before['answer_option']}
        question_changes=[q['source_key'] for q in current_questions if q!=old_questions.get(q['id'])]
        answer_changes=[(q['question_id'],q['ordinal']) for q in current_answers if q!=old_answers.get((q['question_id'],q['ordinal']))]
        staging_mismatches=[q['source_key'] for q in current_staging if q['payload']!=expected.get(q['source_key'])]
        result['postgres']={
            'read_only_transaction':True,'question_rows':len(current_questions),'staging_rows':len(current_staging),
            'question_changes_from_before_authorized_correction':question_changes,
            'answer_changes_from_before_authorized_correction':answer_changes,
            'staging_vs_current_bank_mismatches':staging_mismatches,
            'immutable_option_trigger_enabled':trigger['tgenabled']=='O',
            'current_history_33_293_digest':history,
            'previous_eight_attempts_digest_matches':history=={'count':8,'digest':'44ca81b4b62933bf005c96cbafe99dae'},
        }
        assert not question_changes and set(answer_changes)=={(1359,3),(1359,5)}
        assert not staging_mismatches and result['postgres']['immutable_option_trigger_enabled']
    atomic_json(OUT/'full-semantic-verification.json',result)
    print(json.dumps(result,ensure_ascii=False,indent=2))
    return result


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--postgres',action='store_true')
    verify(parser.parse_args().postgres)
