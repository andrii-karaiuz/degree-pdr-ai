"""Persist the reviewed video-to-bank identity, never editorial approvals.

Review covers all ten contact sheets, the continuous 1..100 source navigator,
full bank variants and source captions. Sampled frame timestamps are moments at
which the question is visibly present, not invented exact transition times.
"""
import hashlib,json,shutil
from pathlib import Path
from hardest_video_inventory import ROOT,write,norm
from analyze_additional_ranking_video import OUT,PRIVATE,BANK,VIDEO

# Scrolled stems and short trips back to an earlier source question are not new
# bank questions. These corrections were checked directly on the source images.
CORRECT={10:'9:3',11:'9:3',12:'9:3',13:'3:6',85:'2:4',86:'2:4',87:'2:4',103:'14:25',109:'39:1',110:'39:1',118:'17:8'}
SKIP={1,58,118} # introduction, opened navigation menu, final results overlay
ALTERNATIVES={52:['30:13','56:21']}
# Returning to questions 36/40 and immediately opening 37/41 again is observable
# in the blue navigator, and must not inflate the unique question count.
RETURN_TO={43:36,44:37,49:40,50:41}
CONTINUED={10:8,11:8,12:8,14:9,59:48,85:73,86:73,87:73,103:88,109:93,110:93}


def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()


def main():
    bank=json.loads(BANK.read_text(encoding='utf8'));by={q['source_key']:q for q in bank['questions']}
    baseline=json.loads((OUT/'baseline.json').read_text(encoding='utf8'));main_ids=set(baseline['main_ids'])
    runs=json.loads((OUT/'screen-runs.json').read_text(encoding='utf8'))
    metadata=json.loads((PRIVATE/'source.info.json').read_text(encoding='utf8'))
    video_sha=sha(PRIVATE/'source.mp4');positions={};visits=[];position=0
    for i,r in enumerate(runs,1):
        if i in SKIP:continue
        if i in RETURN_TO:pos=RETURN_TO[i]
        elif i in CONTINUED:pos=CONTINUED[i]
        else:position+=1;pos=position
        # The incrementing counter resumes at its highest visited question.
        position=max(position,pos)
        candidates=ALTERNATIVES.get(i) or [CORRECT.get(i) or r['evidence']['candidates'][0]['source_key']]
        if pos in positions:
            assert positions[pos]['possible_source_keys']==candidates,(i,pos,candidates,positions[pos])
            positions[pos]['runs'].append(i);positions[pos]['last_sample']=r['last_sample']
        else:
            # For a scrolled duplicate choose the first complete frame of the
            # question as evidence, and keep all intervals in the audit trail.
            positions[pos]={'video_position':pos,'possible_source_keys':candidates,'runs':[i],
                'first_sample':r['first_sample'],'last_sample':r['last_sample'],'evidence':r['evidence']}
        if not visits or visits[-1]['video_position']!=pos:visits.append({'video_position':pos,'at':r['first_sample']})
    assert set(positions)==set(range(1,101)),sorted(positions)
    records=[];unresolved=[];candidates=[];(OUT/'frames').mkdir(exist_ok=True)
    for pos,r in positions.items():
        qs=[by[key] for key in r['possible_source_keys']]
        # Detect every truly indistinguishable bank duplicate, rather than
        # choosing a convenient section ID from otherwise identical content.
        q=qs[0];signature=lambda q:(norm(q['body']),[norm(o['body']) for o in q['options']],[im['sha256'] for im in q['images']])
        duplicates=[x['source_key'] for x in bank['questions'] if signature(x)==signature(q)]
        assert set(duplicates)==set(r['possible_source_keys']),(pos,duplicates,r['possible_source_keys'])
        src=ROOT/r['evidence']['frame'];dst=OUT/'frames'/src.name
        if not dst.exists():shutil.copy2(src,dst)
        row={'video_position':pos,'youtube_id':VIDEO,'video_title':metadata['title'],
            'start_seconds':r['first_sample'],'timestamp_kind':'verified_visible_frame',
            'first_appearance_bracket':[max(0,r['first_sample']-10),r['first_sample']],
            'evidence_seconds':r['evidence']['sample_seconds'],'frame_path':'../../generated/hardest-questions/'+VIDEO+'/frames/'+src.name,
            'frame_sha256':sha(dst),'video_sha256':video_sha,'possible_source_keys':r['possible_source_keys'],
            'screen_runs':r['runs'],'review_method':'visual_text_bank_original_image_and_captions',
            'independent_expert_review':False}
        if len(qs)>1:
            row.update(status='manual_identity_choice',reason='Обидва записи банку мають однакові текст, усі варіанти та ключ; номера банку у відео немає. Жоден ID не обрано автоматично.')
            unresolved.append(row)
        else:
            row.update(status='verified_identity',question_id=q['id'],source_key=q['source_key'],already_main=q['id'] in main_ids)
            records.append(row)
        for alternative_index,q in enumerate(qs,1):
            proof={'status':'verified','method':'frame_text_and_bank_image_review','question_sha256':q['question_sha256'],
                'question_text_checked':True,'bank_record_checked':True,'image_checked':True,'independent_expert_review':False,
                'reviewer':'codex:PgW2PEgoUnA-visual-bank-review','note':'Зіставлено зміст запитання й зображення з оригіналом банку. Повний запис і ключ узято з банку, а не з відповіді автора відео.'}
            candidate={'question_id':q['id'],'source_key':q['source_key'],'body':q['body'],
                'options':[{'ordinal':o['ordinal'],'body':o['body']} for o in q['options']],
                'images':[{'sha256':im['sha256']} for im in q['images']],
                'source':f"Відео {VIDEO} · позиція {pos} · {r['first_sample']:g} с",'source_position':pos,
                'mapping_method':'reviewed_video_frame','youtube_id':VIDEO,'video_title':metadata['title'],
                'start_seconds':r['evidence']['sample_seconds'],'video_position':pos,'frame_path':row['frame_path'],
                'frame_sha256':row['frame_sha256'],'mapping_review':proof}
            if len(qs)>1:candidate.update(alternative_group=VIDEO+f'-position-{pos}',alternative_index=alternative_index,alternative_keys=r['possible_source_keys'])
            candidates.append(candidate)
    ids=[r['question_id'] for r in records];unique=set(ids);existing=unique&main_ids;new=unique-main_ids
    summary={'source_video':VIDEO,'title':metadata['title'],'duration_seconds':8222.754,'source_positions':len(positions),
        'unambiguously_mapped_positions':len(records),'unique_mapped_ids':len(unique),'already_main_unique':len(existing),
        'new_unique_ids':len(new),'unresolved_positions':len(unresolved),'unknown_content_positions':0,
        'repeated_question_visits':len(visits)-100,'repeated_ids_across_distinct_source_positions':len(ids)-len(unique),
        'enough_for_20':len(new)>=20,'shortfall':max(0,20-len(new)),'new_editorial_approvals':0,'database_writes':0,
        'timestamp_precision':'Кадри перевірено з кроком 10 с. Посилання ведуть на перевірений видимий кадр; це не точний час початку репліки.'}
    write(OUT/'reviewed-mapping.json',{'summary':summary,'records':sorted(records,key=lambda x:x['video_position']),'unresolved':unresolved,'visits':visits})
    write(OUT/'video-candidates.json',{'format':'pdr-video-frame-candidates/1','youtube_id':VIDEO,'candidates':candidates})
    print(json.dumps(summary,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
