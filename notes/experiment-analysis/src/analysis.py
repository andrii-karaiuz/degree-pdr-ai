"""Derive one observation per participant and topic from the administrative export."""
from collections import Counter, defaultdict
from datetime import datetime
from itertools import permutations
import re

VERSION='1.0.0'
V3='pilot-18-v3'
TERMS='pilot-18-combined-v3-uk'
ALGORITHMS=('A','B','C')
SETS={'1':[26,28,33,38,42,43,50,51,55,64,65,66,71,95,99],
      '2':[100,104,107,108,117,118,119,120,121,123,124,125,128,132,133],
      '33.2':[1100,1101,1102,1263,1275,1318,1361,1363,1365,1368,1369,1371,1374,1375,1376]}
ROSTER_GROUPS=((1,3,9),(4,5,11),(6,7,12),(8,10,16),(13,15,17),(2,14,18))


def planned_assignments():
    topics=('2','1','33.2')
    for index,(group,algorithms) in enumerate(zip(ROSTER_GROUPS,permutations(ALGORITHMS))):
        mapping=dict(zip(topics,algorithms))
        sequence=topics if index%2==0 else topics[::-1]
        for offset,number in enumerate(group):
            yield f'test{number}',{topic:[i,mapping[topic]] for i,topic in enumerate(sequence[offset:]+sequence[:offset],1)}


ASSIGNMENTS=dict(planned_assignments())


def timestamp(value):
    if value is None:return None
    if not isinstance(value,str):raise ValueError('Часова мітка має бути рядком')
    value=re.sub(r'(\.\d{6})\d+',r'\1',value)
    result=datetime.fromisoformat(value.replace('Z','+00:00'))
    if result.utcoffset() is None:raise ValueError('Часова мітка без часового поясу')
    return result


def ratio(n,d):return 100*n/d if d else None


def seconds(start,end):
    a,b=timestamp(start),timestamp(end)
    return (b-a).total_seconds() if a and b and b>=a else None


def period(start,finish,release):
    if not release:return 'deployment_unrecorded'
    cutoff=timestamp(release['azure_completed_at'])
    start,finish=timestamp(start),timestamp(finish)
    if finish and finish<cutoff:return 'before'
    if start and start>=cutoff:return 'after'
    return 'spans_deployment' if start else 'start_unrecorded'


def study_subject(row, registry):
    raw=row['alias']
    item=registry.get(raw,{})
    group=item.get('group',row.get('roster_group'))
    if group is None:
        match=re.fullmatch(r'test(\d+)',raw)
        number=int(match[1]) if match else None
        group=('main' if number<=15 else 'reserve' if number<=18 else 'technical') if number else 'unknown'
    provenance=item.get('status',row.get('provenance','roster_unverified'))
    return group,provenance


def validate_export(data):
    if data.get('protocol')!=V3 or data.get('export_schema_version')!=2:
        raise ValueError('Потрібен адміністративний експорт схеми 2 для pilot-18-v3')
    for key in ('items','answers','review_plans','behavior','telemetry_coverage','consent_events'):
        if not isinstance(data.get(key),list):raise ValueError(f'Відсутній масив {key}')
    if 'fixed_sets' in data and {x['code']:x['question_ids'] for x in data['fixed_sets']}!=SETS:
        raise ValueError('Експортовані фіксовані набори відрізняються від протоколу')
    if not data['items']:raise ValueError('Експорт не містить призначень')


def metrics(baseline,repeat,stages):
    answered=[r for r in baseline if r.get('is_correct') is not None]
    repeats=[r for r in repeat if r.get('is_correct') is not None]
    first={}
    for row in sorted(repeats,key=lambda r:(r.get('review_stage') or 0,r['position'])):
        first.setdefault(row['question_id'],row)
    before={r['question_id']:r for r in answered}
    paired=[(qid,row,first[qid]) for qid,row in before.items() if qid in first]
    wrong=[pair for pair in paired if not pair[1]['is_correct']]
    improved=sum(b['is_correct'] for _,_,b in wrong)
    complete_active=lambda rows:sum(r['pre_answer_active_ms'] for r in rows)/1000 if rows and all(
        r.get('pre_answer_active_ms') is not None for r in rows) else None
    timed=lambda rows:sum(r.get('pre_answer_active_ms') is not None for r in rows)
    planned=[qid for stage in stages for qid in stage['question_ids']]
    marked=[entry for stage in stages for entry in stage.get('question_selection',[])]
    known=bool(stages) and len(marked)==len(planned) and all(entry.get('reason') for entry in marked)
    theory=sum(s.get('theory_selection',{}).get('mode') in ('brief','full') and bool(
        s.get('theory_selection',{}).get('rule_ids') or s.get('theory_selection',{}).get('material')) for s in stages)
    mapped=sum(isinstance((s.get('decision') or {}).get('curriculum',{}).get('question_rules',{}).get(str(q)),int)
               for s in stages for q in s['question_ids'])
    initial_wrong={qid for qid,r in before.items() if not r['is_correct']}
    repeated=sum(not b['is_correct'] for _,_,b in wrong)
    vd=[s.get('videos') for s in stages]
    return {'baseline_questions':len(baseline),'baseline_answered':len(answered),'baseline_correct':sum(r['is_correct'] for r in answered),
        'baseline_errors':len(initial_wrong),'baseline_pct':ratio(sum(r['is_correct'] for r in answered),15) if len(answered)==15 else None,
        'baseline_active_s':complete_active(answered),'baseline_active_n':timed(answered),
        'baseline_duration_s':seconds(baseline[0]['started_at'],baseline[0]['finished_at']) if baseline else None,
        'planned':len(planned) if stages else None,'unique_planned':len(set(planned)) if stages else None,
        'stage_count':len(stages) if stages else None,'planned_mistakes':sum(len(s.get('mistake_ids',[])) for s in stages) if stages else None,
        'mapped_questions':mapped if stages else None,'control_questions':sum(e['reason']=='control' for e in marked) if known else None,
        'theory_stages':theory if stages else None,'video_fragments':sum(len(v) for v in vd) if vd and all(isinstance(v,list) for v in vd) else None,
        'repeat_answered':len(repeats),'repeat_correct':sum(r['is_correct'] for r in repeats),
        'repeat_pct':ratio(sum(r['is_correct'] for r in repeats),len(repeats)),
        'repeat_active_s':complete_active(repeats),'repeat_active_n':timed(repeats),
        'repeat_duration_s':None,'repeat_span_s':None,'paired_n':len(paired),
        'paired_before_pct':ratio(sum(a['is_correct'] for _,a,_ in paired),len(paired)),
        'paired_after_pct':ratio(sum(b['is_correct'] for _,_,b in paired),len(paired)),
        'delta_pp':ratio(sum(int(b['is_correct'])-int(a['is_correct']) for _,a,b in paired),len(paired)),
        'initial_errors_planned':len(initial_wrong.intersection(planned)) if stages else None,
        'initial_errors_retested':len(wrong),'errors_corrected':improved,'errors_repeated':repeated,
        'correction_pct':ratio(improved,len(wrong)),'repeated_error_pct':ratio(repeated,len(wrong)),
        'unpaired_review_n':len(set(first)-set(before)),
        'unpaired_review_correct':sum(first[q]['is_correct'] for q in set(first)-set(before))},paired


def analyze(data, registry=None, final=False):
    validate_export(data)
    registry=registry or {}
    technical_runs=set(registry.get('technical_runs',[]))
    registry=registry.get('participants',registry)
    aliases=sorted({row['alias'] for row in data['items']})
    already_pseudonymized=all(re.fullmatch(r'P\d{2,4}',key) for key in aliases)
    pseudonyms={key:key if already_pseudonymized else f'P{index:02d}' for index,key in enumerate(aliases,1)}
    exclusions=[]; quality=[]; results=[]; pairs=[]; people=[]; stages_out=[]; behavior=[]; releases=[]; balance=[]
    answer_runs=defaultdict(list); invalid_runs=set(); invalid_topics=set(); positions=set(); questions=set()
    plans={}; event_runs=defaultdict(list); seen=set(); consent=defaultdict(list)
    roster={}; assignments={}; by_person=defaultdict(list); evidence_rows=[]
    cov={}
    run_codes={}
    def code(rid):return run_codes.setdefault(rid,f'R{len(run_codes)+1:04d}') if rid else None
    def note(table,alias,topic,reason,**extra):
        table.append(dict(participant=pseudonyms.get(alias,'поза реєстром'),topic=topic,reason=reason,**extra))
    for row in data['telemetry_coverage']:
        rid=row['run_id']
        if rid in cov:
            note(quality,row.get('alias'),row.get('topic_code'),'дубль зведення телеметрії',run=code(rid))
        cov[rid]=row
    for item in data['items']:
        alias,topic=item['alias'],item['topic'];group,status=study_subject(item,registry)
        roster.setdefault(alias,(group,status,item)); key=alias,topic
        if (key in assignments or topic not in SETS or item.get('assigned') not in ALGORITHMS
                or item.get('position') not in (1,2,3) or item.get('protocol_version',V3)!=V3):
            invalid_topics.add(key);note(quality,alias,topic,'хибне або дубльоване призначення');continue
        expected=ASSIGNMENTS.get(alias,{}).get(topic) or item.get('expected_assignment')
        if expected and [item['position'],item['assigned']]!=expected:
            invalid_topics.add(key);note(quality,alias,topic,'розбіжність із затвердженим розподілом')
        assignments[key]=item;by_person[alias].append(item)
        balance.append(dict(participant=pseudonyms[alias],group=group,admission=item['admission'],topic=topic,
                            position=item['position'],assigned=item['assigned'],expected_checked=expected is not None))
    for alias,items in by_person.items():
        if len(items)!=3 or {x['assigned'] for x in items}!=set(ALGORITHMS) or {x['position'] for x in items}!={1,2,3}:
            invalid_topics.update((alias,topic) for topic in SETS);note(quality,alias,None,'порушення схеми трьох тем / A/B/C')
    for e in data['consent_events']:
        if e.get('version')==TERMS:consent[e['alias'],e['scope']].append(e)
    for row in data['answers']+data.get('historical_answers',[]):
        alias,topic,rid=row['alias'],row['topic_code'],row['run_id']
        key=rid,row['position']; item=rid,row['question_id']
        if key in positions or item in questions:
            invalid_runs.add(rid);note(quality,alias,topic,'дубль позиції або запитання',run=code(rid));continue
        positions.add(key);questions.add(item);answer_runs[rid].append(row)
    current=defaultdict(list)
    for rid,rows in answer_runs.items():
        rows.sort(key=lambda r:r['position']); first=rows[0]
        alias,topic,phase,protocol=(first[x] for x in ('alias','topic_code','phase','protocol_version'))
        start,finish=timestamp(first['started_at']),timestamp(first['finished_at'])
        problems=[]
        if not start or finish and finish<start:problems.append('некоректні межі часу')
        if any(tuple(r[x] for x in ('alias','topic_code','phase','protocol_version','started_at','finished_at'))!=
               tuple(first[x] for x in ('alias','topic_code','phase','protocol_version','started_at','finished_at')) for r in rows):
            problems.append('неузгоджені метадані проходження')
        if [r['position'] for r in rows]!=list(range(1,len(rows)+1)):problems.append('неповний порядок позицій')
        for r in rows:
            at=timestamp(r['answered_at']); answer=r.get('is_correct')
            if ((at is None)!=(answer is None) or answer is not None and (type(answer) is not bool or
                    r.get('selected_ordinal') is None or r.get('correct_ordinal') is None or
                    answer!=(r['selected_ordinal']==r['correct_ordinal']))):problems.append('некоректна відповідь')
            if at and (start and at<start or finish and at>finish):problems.append('час відповіді поза проходженням')
            active=r.get('pre_answer_active_ms'); wall=r.get('pre_answer_observed_wall_ms')
            if any(v is not None and (not isinstance(v,(float,int)) or v<0) for v in (active,wall,r.get('elapsed_ms'))) or (
                active is not None and wall is not None and active>wall):
                problems.append('некоректний вимір тривалості')
        if protocol==V3:
            if phase not in ('baseline','review') or topic not in SETS:problems.append('етап поза протоколом v3')
            elif phase=='baseline' and [x['question_id'] for x in rows]!=SETS[topic]:problems.append('початковий набір відрізняється від 15 затверджених ID')
            elif phase=='review' and any(r['question_id'] not in SETS[topic] for r in rows):problems.append('запитання повторення поза затвердженим набором')
            if finish and any(r['is_correct'] is None for r in rows):problems.append('завершений блок має пропуски')
            if rid in technical_runs or first.get('provenance')=='technical':
                invalid_runs.add(rid);note(exclusions,alias,topic,'технічне проходження',protocol=V3,run=code(rid))
            if (alias,topic) not in assignments:
                invalid_runs.add(rid);note(exclusions,alias,topic,'немає призначення в поточному реєстрі',run=code(rid))
            current[alias,topic,phase].append(rid)
        else:note(exclusions,alias,topic,'історичний протокол',protocol=protocol,run=code(rid))
        for p in sorted(set(problems)):
            invalid_runs.add(rid);note(quality,alias,topic,p,run=code(rid))
    for event in data['behavior']+data.get('completed_review_behavior',[]):
        alias,topic,rid=event['alias'],event['topic_code'],event['run_id'];eid=event.get('event_id')
        if eid in seen or not eid:
            note(quality,alias,topic,'дубль або відсутній ID телеметрії',run=code(rid));continue
        seen.add(eid);rows=answer_runs.get(rid,[])
        observed,received=timestamp(event['observed_at']),timestamp(event['received_at'])
        active,wall=event.get('active_ms'),event.get('wall_ms')
        if not rows or rows[0]['alias']!=alias or rows[0]['topic_code']!=topic or not any(
                row['question_id']==event['question_id'] for row in rows) or not (observed and received) or (
                received-observed).total_seconds()<-5 or observed<timestamp(rows[0]['started_at']) or (
                active is not None and (active<0 or wall is None or active>wall)):
            note(quality,alias,topic,'телеметрія поза контекстом або з некоректним часом',run=code(rid));continue
        event_runs[rid].append(event)
    for plan in data['review_plans']:
        key=plan['alias'],plan['topic_code']
        if plan['protocol_version']!=V3:continue
        if key in plans:
            invalid_topics.add(key);note(quality,*key,'дубль плану повторення')
        plans[key]=plan
    for (alias,topic),item in assignments.items():
        group,provenance,person=roster[alias]; participant=pseudonyms[alias]
        cutoff=timestamp(item.get('accepted_at')); end=timestamp(item.get('withdrawn_at'))
        has_survey=item.get('questionnaire_saved',item.get('questionnaire') is not None)
        current_consent=bool(item.get('participation_current') and cutoff and not end and
                             item.get('participation_version')==TERMS and has_survey)
        scopes=[sorted(consent[alias,scope],key=lambda row:timestamp(row['recorded_at'])) for scope in ('participation','behavior')]
        if current_consent and any(not history or not history[-1]['granted'] for history in scopes):
            note(quality,alias,topic,'не підтверджено дві чинні області згоди в історії експорту')
            current_consent=False
        reasons=[]
        if group=='technical' or provenance=='technical':reasons.append('технічний профіль')
        elif group not in ('main','reserve') or provenance not in ('roster_unverified','confirmed'):
            reasons.append('непідтверджена класифікація профілю')
        if item['admission']!='active':reasons.append('неактивний або резервний профіль')
        if not current_consent:reasons.append('відсутня чинна згода v3 або анкета')
        if final and provenance!='confirmed':reasons.append('походження не підтверджене організатором')
        for reason in reasons:note(exclusions,alias,topic,reason,protocol=V3)
        baseline_ids=current[alias,topic,'baseline'];rid=baseline_ids[0] if len(baseline_ids)==1 else None
        baseline=answer_runs.get(rid,[])
        base_ok=bool(baseline and baseline[0]['finished_at'] and rid not in invalid_runs and (alias,topic) not in invalid_topics)
        if len(baseline_ids)>1:note(quality,alias,topic,'більше одного початкового тесту')
        if cutoff and baseline and timestamp(baseline[0]['started_at'])<cutoff:
            base_ok=False;note(quality,alias,topic,'старт до прийняття умов v3')
        if not base_ok:note(exclusions,alias,topic,'початковий тест відсутній, незавершений або непридатний',run=code(rid))
        plan=plans.get((alias,topic));stages=sorted(plan['stages'],key=lambda s:s['position']) if plan else []
        topic_stages=[]
        review_ids=[s['run_id'] for s in stages if s.get('run_id')]; review=[]
        valid_plan=bool(stages and plan['assigned']==item['assigned'] and plan['actual'] in ALGORITHMS and (
            plan['actual']==item['assigned'] or item['assigned']=='C' and plan['actual']=='B' and plan.get('fallback_reason')))
        if stages and [s['position'] for s in stages]!=list(range(1,len(stages)+1)):valid_plan=False
        if Counter(review_ids)!=Counter(current[alias,topic,'review']):valid_plan=False
        for stage in stages:
            srid=stage.get('run_id');rows=answer_runs.get(srid,[])
            if (not stage['question_ids'] or not set(stage['question_ids'])<=set(SETS[topic]) or
                not set(stage.get('mistake_ids',[]))<=set(stage['question_ids']) or srid and (srid in invalid_runs or
                 [row['question_id'] for row in rows]!=stage['question_ids'] or not rows or
                 any((r['alias'],r['topic_code'],r['phase'],r['review_stage'])!=(alias,topic,'review',stage['position']) for r in rows) or
                 stage.get('stage_completed_at') and not rows[0]['finished_at'])):valid_plan=False
            review.extend(rows)
            theory=stage.get('theory_selection') or {}; decision=stage.get('decision') or {}; used=stage.get('behavior_used_at_decision') or {}
            topic_stages.append(dict(participant=participant,topic=topic,stage=stage['position'],run=code(srid),
                question_ids=stage['question_ids'],mistake_ids=stage.get('mistake_ids'),selection=stage.get('question_selection'),
                theory_mode=theory.get('mode'),theory_reason=theory.get('reason'),rules=theory.get('rule_ids'),
                planned_rule_context=decision.get('curriculum'),algorithm_version=plan.get('algorithm_version'),
                planner_policy=decision.get('planner_policy'),strategy_reason=decision.get('strategy_reason'),
                behavior_rules=used.get('rules'),priority_changed=used.get('priority_changed'),guided_theory=used.get('guided_theory')))
        all_initial=[current[alias,t,'baseline'] for t in SETS]
        if review_ids and (any(len(rids)!=1 or rids[0] in invalid_runs or not answer_runs[rids[0]][0]['finished_at'] for rids in all_initial)
                           or valid_plan and min(timestamp(answer_runs[x][0]['started_at']) for x in review_ids if answer_runs[x]) < max(
                                   timestamp(answer_runs[rids[0]][0]['finished_at']) for rids in all_initial)):
            valid_plan=False;note(quality,alias,topic,'повторення перед завершенням усіх трьох тем')
        complete=bool(valid_plan and plan['completed_at'] and all(s.get('stage_completed_at') and s.get('run_id') for s in stages))
        if plan and not valid_plan:note(quality,alias,topic,'план не відповідає призначенню або проходженням')
        if not complete:note(exclusions,alias,topic,'повторення відсутнє, незавершене або непридатне')
        get_starts=lambda ids:[answer_runs[x][0]['started_at'] for x in ids if answer_runs[x]]
        start_order=sorted((timestamp(get_starts(ids)[0]),t) for t in SETS if (ids:=current[alias,t,'baseline']) and get_starts(ids))
        actual_order={t:n for n,(_,t) in enumerate(start_order,1)}.get(topic)
        usable=not reasons and base_ok
        stages_out.extend(dict(s,review_in_analysis=usable and complete) for s in topic_stages)
        row=dict(participant=participant,topic=topic,group=group,provenance=provenance,assigned=item['assigned'],
                 actual=plan.get('actual') if plan else None,fallback=plan.get('fallback_reason') if plan else None,
                 assigned_order=item['position'],observed_order=actual_order,baseline_complete=base_ok,review_complete=complete,
                 baseline_in_analysis=usable,review_in_analysis=usable and complete)
        values,match=metrics(baseline,review,stages);row.update(values)
        durations=[seconds(answer_runs[x][0]['started_at'],answer_runs[x][0]['finished_at']) for x in review_ids if answer_runs[x]]
        if complete and durations and all(v is not None for v in durations):
            row['repeat_duration_s']=sum(durations)
            row['repeat_span_s']=seconds(min(get_starts(review_ids),key=timestamp),plan['completed_at'])
        versions=sorted({e['telemetry_version'] for x in [rid,*review_ids] for e in event_runs[x]
                         if e.get('learning_stage')=='in_test' and e.get('telemetry_version') is not None})
        row['telemetry_versions']=versions or None
        row['mixed_telemetry']=len(versions)>1
        presentation=(plan or {}).get('web_review_presentation') or {}
        row['review_period']=presentation.get('period')
        version=(data.get('web_review_release') or {})
        for marker,flag in (('normative_context','first_normative_context_at'),('navigation','first_compact_navigation_at')):
            row[marker+'_version']=version.get(marker+'_version') if presentation.get(flag) else 0 if row['review_period']=='before' else None
        row['baseline_telemetry_period']=period(baseline[0]['started_at'],baseline[0]['finished_at'],data.get('web_telemetry_release')) if baseline else None
        row['review_telemetry_period']=period(min(get_starts(review_ids),key=timestamp),(plan or {}).get('completed_at'),data.get('web_telemetry_release')) if get_starts(review_ids) else None
        results.append(row)
        for qid,a,b in match:
            if usable and complete:pairs.append(dict(participant=participant,topic=topic,assigned=item['assigned'],
                actual=plan['actual'],question_id=qid,before=a['is_correct'],after=b['is_correct']))
        stages_rules=[s.get('behavior_used_at_decision') or {} for s in stages]
        flags=Counter(flag for stage in stages_rules for info in (stage.get('rules') or {}).values() for flag in info['flags'])
        events=[e for x in [rid,*review_ids] for e in event_runs[x]]
        reconstructed=(plan or {}).get('behavior_input_reconstruction') or {}
        timing_by_question={(entry.get('run_id'),entry.get('question_id')):entry for entry in reconstructed.get('incorrect_timing',[])}
        for visit in reconstructed.get('visits',[]):
            detail={k:v for k,v in visit.items() if k!='run_id'}
            timing={k:v for k,v in timing_by_question.get((visit.get('run_id'),visit.get('question_id')),{}).items() if k!='run_id'}
            evidence_rows.append(dict(participant=participant,topic=topic,run=code(visit.get('run_id')),
                cutoff=reconstructed.get('cutoff'),timing_evidence=timing or None,**detail))
        behavior.append(dict(participant=participant,topic=topic,assigned=item['assigned'],actual=row['actual'],
            eligible=usable,plan_available=bool(plan),decision_reason=(plan or {}).get('reason'),fallback=row['fallback'],
            c_observed=any(stages_rules) if row['actual']=='C' else None,flags=dict(flags) if any(stages_rules) else None,
            priority_changed=any(s.get('priority_changed') for s in stages_rules) if any(stages_rules) else None,
            guided_theory=any(s.get('guided_theory') for s in stages_rules) if any(stages_rules) else None,
            reconstruction=(plan or {}).get('behavior_input_reconstruction') is not None if plan else None,
            reconstruction_rule_match=reconstructed.get('matches_saved_rule_summaries'),
            observed_question_visits=reconstructed.get('observations'),valid_timing=reconstructed.get('valid_timing'),
            thresholds=data.get('behavior_thresholds') if plan else None,
            **{kind:sum(e['kind']==kind for e in events) if events else None for kind in ('explanation','image','theory','view','leave','move')},
            completed_review_events=sum(e.get('learning_stage')=='completed_review' for e in events) if events else None,
            backwards=sum(e.get('backwards') is True for e in events) if events else None,
            skips=sum(e.get('skipped') is True for e in events) if events else None,
            mouse_supported_events=sum(e.get('mouse_supported') is True for e in events) if events else None,
            hover_returns=sum(e['hover_returns'] for e in events if e.get('hover_returns') is not None)
                if any(e.get('hover_returns') is not None for e in events) else None,
            explanation_s=round(sum(e['explanation_ms'] for e in events if e.get('explanation_ms') is not None)/1000,3)
                if any(e.get('explanation_ms') is not None for e in events) else None,
            image_s=round(sum(e['image_ms'] for e in events if e.get('image_ms') is not None)/1000,3)
                if any(e.get('image_ms') is not None for e in events) else None,
            theory_reading_s=None,video_playback_s=None))
        for x in [*baseline_ids,*review_ids]:
            if not answer_runs[x]:continue
            run=answer_runs[x][0];export=cov.get(x,{})
            verified=bool(export)
            presentation_period=export.get('review_presentation_period')
            presentation_versions={}
            if run['phase']=='review':
                for marker,flag in (('normative_context','first_normative_context_at'),('navigation','first_compact_navigation_at')):
                    first_use=timestamp(presentation.get(flag))
                    start,finish=timestamp(run['started_at']),timestamp(run['finished_at'])
                    if first_use and start and first_use<=start and x==review_ids[0]:
                        presentation_versions[marker+'_version']=row[marker+'_version']
                    elif first_use and start and finish and start<=first_use<=finish:
                        presentation_versions[marker+'_version']=row[marker+'_version']
                    elif presentation_period=='before' or row['review_period']=='before':
                        presentation_versions[marker+'_version']=0
            releases.append(dict(participant=participant,topic=topic,run=code(x),phase=run['phase'],
                telemetry_period=export.get('run_period') or period(run['started_at'],run['finished_at'],data.get('web_telemetry_release')),
                telemetry_versions=export.get('version_counts') or None,
                review_presentation_period=presentation_period,
                normative_context_version=presentation_versions.get('normative_context_version'),
                navigation_version=presentation_versions.get('navigation_version'),
                plan_normative_context_version=row['normative_context_version'] if run['phase']=='review' else None,
                plan_navigation_version=row['navigation_version'] if run['phase']=='review' else None,
                coverage_found=verified,event_counts=export.get('event_counts'),
                answers_with_active_time=export.get('answers_with_active_time'),
                answers_with_elapsed_time=export.get('answers_with_elapsed_time')))
    for alias,(group,provenance,item) in roster.items():
        rows=[r for r in results if r['participant']==pseudonyms[alias]]
        people.append(dict(participant=pseudonyms[alias],group=group,status=item['admission'],provenance=provenance,
            consent=bool(item.get('participation_current')),complete_baselines=sum(r['baseline_complete'] for r in rows),
            complete_reviews=sum(r['review_complete'] for r in rows),included_baselines=sum(r['baseline_in_analysis'] for r in rows),
            included_reviews=sum(r['review_in_analysis'] for r in rows)))
    return dict(results=results,pairs=pairs,people=people,balance=balance,quality=quality,exclusions=exclusions,
                stages=stages_out,behavior=behavior,releases=releases,behavior_evidence=evidence_rows)
