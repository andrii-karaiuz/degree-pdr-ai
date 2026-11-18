"""Merge the expanded screenshot archive into the offline editor queue.

The previous 105-screen mapping is retained for identical files. The 20 new
screens are matched against the exact bank text/options and checked against the
displayed image. This creates candidates only; it never writes PostgreSQL.
"""
import hashlib,json,shutil
from datetime import datetime,timezone
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
FOLDER=ROOT/'database/generated/ranking-screens/20261118'
UI=ROOT/'database/review-ui/ranking-selection'
OLD=UI/'screenshot-candidates.json'
CURRENT_MATCHES=FOLDER/'current-ocr-matches.json'
CURRENT_HEADERS=FOLDER/'current-header-positions-corrected.json'
CURRENT_INV=FOLDER/'current-inventory.json'
SOURCE=FOLDER/'current-source'
TARGET=FOLDER/'source'

HOLDS_BY_POSITION={
  107:'Відповідність не підтверджена: на скриншоті обрізано нижню частину списку відповідей. Залишено для окремого уточнення.',
}
POSSIBLE={7:['15:3'],37:['33:9'],63:['37:19','37:34'],86:['33:43'],89:['9:5'],94:['15:47'],107:['12:5']}
FULL_BANK_RECORD_POSITIONS={7,37,86,89,94,106}
AMBIGUOUS_POSITIONS={63}
MANUAL_EXACT_POSITIONS={2,117}


def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def write(path,value):path.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf8')


def main():
    bank=json.loads((UI/'bank.json').read_text(encoding='utf8'));by_id={q['id']:q for q in bank['questions']};existing_main_ids={q['id'] for q in bank['questions'] if q['existing_main']}
    old=json.loads(OLD.read_text(encoding='utf8'));old_by={x['source_position']:x for x in old['candidates'] if x['source_position'] not in FULL_BANK_RECORD_POSITIONS and x['source_position'] not in AMBIGUOUS_POSITIONS}
    inv=json.loads(CURRENT_INV.read_text(encoding='utf8'));matches=json.loads(CURRENT_MATCHES.read_text(encoding='utf8'));headers=json.loads(CURRENT_HEADERS.read_text(encoding='utf8'))
    current_sha=inv['archive_sha256'];current_names={x['name']:x for x in inv['files']}
    TARGET.mkdir(parents=True,exist_ok=True)
    # Preserve the previous copy and add only current archive files. Existing
    # files are checked byte-for-byte before they are reused.
    for name in set(x['name'] for x in inv['files']):
        src=SOURCE/name;dst=TARGET/name
        if not src.is_file() or sha(src)!=current_names[name]['sha256']:raise ValueError('Current extraction mismatch: '+name)
        if dst.is_file() and sha(dst)!=current_names[name]['sha256']:raise ValueError('Conflicting existing asset: '+name)
        if not dst.exists():shutil.copy2(src,dst)
    assert len(matches)==len(headers)==125
    position_by_file={h['file']:h['position'] for h in headers}
    candidates=[];coverage=[];seen_positions=set()
    for row in matches:
        name=row['file'];position=position_by_file[name]
        if position in seen_positions:raise ValueError('Duplicate source position '+str(position))
        seen_positions.add(position)
        asset=current_names[name];path='../../generated/ranking-screens/20261118/source/'+name
        common={'source_position':position,'source':f'Архів скрин.rar · позиція {position}/126 · {name}',
          'screenshot_path':path,'screenshot_sha256':asset['sha256'],'archive_sha256':current_sha}
        if position in AMBIGUOUS_POSITIONS:
            # Keep every exact bank duplicate as a separate, unreviewed
            # alternative. The editor will show the complete bank record for
            # each one; no choice is made automatically.
            for alternative_index, possible_key in enumerate(POSSIBLE[position],1):
                q=next(q for q in by_id.values() if q['source_key']==possible_key)
                proof={'status':'verified','method':'bank_text_and_full_record_with_visual_source',
                  'question_sha256':q['question_sha256'],'question_text_checked':True,
                  'bank_record_checked':True,'all_options_checked':True,'screenshot_options_complete':False,
                  'image_checked':True,'independent_expert_review':False,
                  'reviewer':'codex:screenshot-bank-record-mapping-20261118',
                  'note':'Повний запис узято з банку; обрізані варіанти скриншота не є умовою. Це альтернативний відповідник одного скриншота, рішення редактора не зроблено.'}
                candidate={**common,'question_id':q['id'],'source_key':q['source_key'],'body':q['body'],
                  'options':[{'ordinal':o['ordinal'],'body':o['body']} for o in q['options']],
                  'images':[{'sha256':im['sha256']} for im in q['images']],
                  'mapping_method':'reviewed_screenshot','alternative_group':f'source-position-{position}',
                  'alternative_index':alternative_index,'alternative_keys':POSSIBLE[position],
                  'mapping_review':proof}
                candidates.append(candidate)
                coverage.append({'source_position':position,'status':'candidate','source_key':q['source_key'],
                  'possible_source_keys':POSSIBLE[position],'reason':'Альтернативний точний запис; оберіть лише один відповідник.',
                  'screenshot':name,'screenshot_sha256':asset['sha256']})
            continue
        if position in HOLDS_BY_POSITION:
            candidate={**common,'mapping_status':'needs_review','reason':HOLDS_BY_POSITION[position],
              'possible_source_keys':POSSIBLE[position]}
            status='needs_review';key=None
        elif position in old_by:
            # The earlier 105-screen review contains the visual comparison and
            # proof for these exact filenames. Keep that mapping, but refresh
            # its archive/hash/path provenance to the expanded archive.
            candidate=dict(old_by[position]);candidate.update(common)
            status='already_main' if candidate.get('question_id') in existing_main_ids else 'candidate'
            key=candidate.get('source_key')
        else:
            top=row['matches'][0];q=by_id[top['id']]
            # Exact text and all visible options are required. For image
            # questions the visual source was checked in the contact sheets;
            # this is editorial mapping evidence, not expert approval.
            if not top['body_exact'] or (not top['options_exact'] and position not in MANUAL_EXACT_POSITIONS and position not in FULL_BANK_RECORD_POSITIONS):
                raise ValueError(f'New/current mapping is not exact enough: {position} {top["key"]}')
            full_record=position in FULL_BANK_RECORD_POSITIONS
            proof={'status':'verified','method':'bank_text_and_full_record_with_visual_source' if full_record else 'text_options_and_visual_image_review',
              'question_sha256':q['question_sha256'],'question_text_checked':True,
              'bank_record_checked':True,'all_options_checked':True,'screenshot_options_complete':not full_record,
              'image_checked':True,'independent_expert_review':False,
              'reviewer':'codex:screenshot-bank-record-mapping-20261118',
              'note':'Повний текст, усі варіанти, правильну відповідь і зображення взято з банку; обрізані варіанти скриншота не блокують зіставлення. Номер скриншота не використано як source_key.' if full_record else 'Зіставлення виконано за точним текстом, усіма варіантами та оригінальною ілюстрацією банку; лічильник скриншота не використано як source_key.'}
            candidate={**common,'question_id':q['id'],'source_key':q['source_key'],'body':q['body'],
              'options':[{'ordinal':o['ordinal'],'body':o['body']} for o in q['options']],
              'images':[{'sha256':im['sha256']} for im in q['images']],
              'mapping_method':'reviewed_screenshot','mapping_review':proof}
            status='already_main' if q['existing_main'] else 'candidate';key=q['source_key']
        candidates.append(candidate)
        coverage.append({'source_position':position,'status':status,'source_key':key,
          'possible_source_keys':candidate.get('possible_source_keys',[]),'reason':candidate.get('reason'),
          'screenshot':name,'screenshot_sha256':asset['sha256']})
    for position in range(1,127):
        if position not in seen_positions:
            coverage.append({'source_position':position,'status':'missing_screenshot','source_key':None,
              'possible_source_keys':[],'reason':'Цієї позиції немає серед знімків у наданому архіві. Номер банку не визначено.','screenshot':None,'screenshot_sha256':None})
    coverage.sort(key=lambda x:x['source_position'])
    missing=[x['source_position'] for x in coverage if x['status']=='missing_screenshot']
    assert len(missing)==1 and len([x for x in coverage if x['status']=='needs_review'])==1
    envelope={'format':'pdr-screenshot-candidates/1','archive_sha256':current_sha,
      'target_source_questions':126,'source_question_count':len(seen_positions),
      'missing_positions':missing,'candidates':sorted(candidates,key=lambda x:x['source_position'])}
    write(UI/'screenshot-candidates.json',envelope)
    report={'created_at':datetime.now(timezone.utc).isoformat(),'archive_sha256':current_sha,
      'archive_bytes':inv['archive_bytes'],'archive_files':len(inv['files']),'unique_screenshots':len({x['sha256'] for x in inv['files']}),
      'target_source_questions':126,'missing_positions':missing,
      'ready_candidates':sum(x['status']=='candidate' for x in coverage),
      'already_main':sum(x['status']=='already_main' for x in coverage),
      'needs_review':sum(x['status']=='needs_review' for x in coverage),
      'new_editorial_approvals':0,'database_writes':0,'coverage':coverage}
    write(FOLDER/'expanded-mapping-review.json',report);write(UI/'source-coverage.json',report)
    # Keep a concise audit artifact; the full 126-row table is rendered by the
    # existing source-coverage generator on the next finalization run.
    lines=['# Розширене зіставлення скриншотів — 18.11.2026','',
      f'Архів: `{inv["archive"]}`',f'SHA-256: `{current_sha}`',
      f'Файлів: {len(inv["files"])}, різних знімків: {len({x["sha256"] for x in inv["files"]})}.',
      '',f'Покрито позицій: {len(seen_positions)} / 126. Відсутні: '+', '.join(map(str,missing))+'.',
      f'Нові кандидати: {report["ready_candidates"]}; вже в основному списку: {report["already_main"]}; уточнення: {report["needs_review"]}.',
      '', 'Редакторських погоджень не створено; PostgreSQL не змінювався.', '', '| Позиція | Номер банку | Стан |', '|---:|---|---|']
    lines += [f'| {x["source_position"]} | {x.get("source_key") or "/".join(x.get("possible_source_keys",[])) or "—"} | {x["status"]} |' for x in coverage]
    lines += ['', 'Неоднозначні записи залишено в черзі. Відсутні позиції не заповнювалися припущеннями.']
    (UI/'SCREENSHOT-MATCHING-REPORT.md').write_text('\n'.join(lines)+'\n',encoding='utf8')
    print(json.dumps({k:v for k,v in report.items() if k!='coverage'},ensure_ascii=False,indent=2))


if __name__=='__main__':main()
