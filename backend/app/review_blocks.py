"""Compose learning blocks from verified rules while keeping every question's source."""
from collections import defaultdict
from itertools import groupby

from .adaptive_review import BLOCK_POLICY, BLOCK_STEP, BLOCK_TARGET, Stage, adapt_stages, split_stage, update_knowledge

MAX_BLOCK_QUESTIONS = 8  # Also the persisted review_plan limit.
MAX_BLOCK_TEXT = 1800
MAX_BLOCK_IMAGES = 8
SEMANTIC_POLICY = 'adaptive-blocks-v3'
MAX_GALLERY_IMAGES = 16
CONCEPT_REVISION = 'e0548c34fc7f2965b91aaad0bead3a2271c7d6035b1d625a90b638a843518bc0'
MASTERY_LEVEL = {'difficult':'low','neutral':'medium','confident':'high'}

CONCEPTS = (
    ('Дорога та проїзна частина', 'part_and_whole',
     'Дорога охоплює споруди й засоби організації руху. Проїзна частина є її елементом для руху нерейкових ТЗ.', 1, (
        ('n1288','автомобільна дорога, вулиця (дорога)'), ('n1352','проїзна частина'))),
    ('Колони учасників руху', 'contrast',
     'Відрізняються учасники та умови. Визначення колони ТЗ включає щонайменше три ТЗ та ввімкнене ближнє світло.', 1, (
        ('n1322','колона пішоходів'), ('n1323','колона транспортних засобів'))),
    ('Оглядовість та обмежена оглядовість', 'contrast',
     'Оглядовість описує можливість бачити з місця водія. Обмежена оглядовість описує видимість дороги в напрямку руху, обмежену геометрією чи об’єктами.', 1, (
        ('n1339','оглядовість'), ('n1338','обмежена оглядовість'))),
    ('Безпека маневру та положення перед поворотом', 'general_and_specific',
     'Пункт 10.1 вимагає перевірити безпеку маневру. Пункт 10.4 додатково визначає положення перед поворотом і винятки.', 10, (
        ('n459','10.1'), ('n463','10.4'))),
    ('Вибір швидкості та реакція на небезпеку', 'related_situations',
     'Пункт 12.1 стосується вибору безпечної швидкості, а 12.3 визначає, як діяти після виявлення небезпеки чи перешкоди.', 12, (
        ('n500','12.1'), ('n502','12.3'))),
    ('Регульовані та нерегульовані переходи', 'contrast',
     'Пункт 18.1 описує дії біля нерегульованого переходу. Пункт 18.2 уточнює обов’язок дати дорогу тим, хто закінчує перехід на регульованій ділянці.', 18, (
        ('n634','18.1'), ('n635','18.2'))),
)


def strategy_for(unique_questions, study_days):
    # Count distinct questions rather than repeated submissions of one item.
    if unique_questions >= 30 or (unique_questions >= 12 and study_days >= 2):
        return 'adaptive','enough_history'
    return 'analytical','limited_history'


def rule_workload(conn, ids):
    return {row['id']:row for row in conn.execute('''SELECT b.id,b.locator,
        lower(coalesce(b.number,btrim(split_part(b.body,' - ',1)))) AS term,s.number AS section,r.source_sha256,
        char_length(b.body) AS text_length,
        (SELECT count(*) FROM regulation_illustration i WHERE i.block_id=b.id AND i.status='approved') AS images
        FROM regulation_block b JOIN regulation_section s ON s.id=b.section_id
        JOIN regulation_revision r ON r.id=b.revision_id AND r.is_current
        WHERE b.id=ANY(%s)''',(list(ids),))}


def curriculum(stage):
    return stage.decision.get('curriculum') or {}


def reviewed_groups(facts):
    rules = {(row['section'],row['locator'],row['term']):identity for identity,row in facts.items()
             if row['source_sha256']==CONCEPT_REVISION}
    for title, relation, rationale, section, pair in CONCEPTS:
        ids = [rules.get((section,locator,term)) for locator,term in pair]
        if all(identity is not None for identity in ids):
            yield {'title':title,'rules':ids,'section':section,'relation':relation,
                   'rationale':rationale,'status':'content_reviewed'}


def coaching_decision(decision, first, current, timing):
    states = {value['state'] for value in current.values()}
    state = 'difficult' if 'difficult' in states else 'confident' if states == {'confident'} else 'neutral'
    return {**decision,'level':MASTERY_LEVEL[state],'target':BLOCK_TARGET[state],'block_limit':BLOCK_TARGET[state],
            'theory':'none' if list(current)==['none'] else 'brief' if state=='confident' else 'full',
            'coaching':{'version':decision.get('planner_policy',BLOCK_POLICY),'state':state,'initial':first,'rules':current,
                        'timing':{**timing,'matched':sum(value.get('timing_matches',0) for value in current.values())}}}


def compose_blocks(stages, facts, *, strategy, reason):
    """Only merge explicit, verified pairs. Question identities and ownership stay fixed."""
    by_rule=defaultdict(list)
    for index,stage in enumerate(stages):
        by_rule[stage.block_id].append((index,stage))
    replace={}
    removed=set()
    reasons={}
    families={}
    for group in reviewed_groups(facts):
        ids=group['rules']
        if any(identity not in by_rule for identity in ids):
            continue
        matching=sorted(item for identity in ids for item in by_rule[identity])
        items=[item for identity in ids for _,item in by_rule[identity]]
        families.update((identity,group) for identity in ids)
        chars=sum(facts[identity]['text_length'] for identity in ids)
        images=sum(facts[identity]['images'] for identity in ids)
        repeated=sum(by_rule[identity][0][1].decision['evidence']['repeated_errors'] for identity in ids)
        count=sum(len(item.question_ids) for item in items)
        coaching=[item.decision.get('coaching') for item in items]
        avoids_singleton=any(sum(len(item.question_ids) for _,item in by_rule[identity])==1 for identity in ids)
        limit=BLOCK_TARGET['neutral'] if all(coaching) and not avoids_singleton and any(
            item['state']!='confident' for item in coaching) else MAX_BLOCK_QUESTIONS
        if count>limit or chars>MAX_BLOCK_TEXT or images>MAX_BLOCK_IMAGES or count+images>13:
            for identity in ids:
                reasons[identity]='separate_workload'
            continue
        if (any(item['state']=='difficult' for item in coaching) if all(coaching)
                else repeated>=4 and (count>=6 or images>=4)):
            for identity in ids:
                reasons[identity]='separate_repeated_errors'
            continue
        first=matching[0][0]
        replace[first]=(items,group)
        removed.update(index for index,_ in matching[1:])

    output=[]
    for index,stage in enumerate(stages):
        if index in removed:
            continue
        items,group=replace.get(index,([stage],None))
        rules=list(dict.fromkeys(item.block_id for item in items if item.block_id is not None))
        question_rules={str(question):item.block_id for item in items for question in item.question_ids}
        ids=[question for item in items for question in item.question_ids]
        decision={**stage.decision,'strategy':strategy,'strategy_reason':reason,'curriculum':{
                'title':group['title'] if group else None,'group':group,'rules':rules,'question_rules':question_rules,
                'family':families.get(stage.block_id) or curriculum(stage).get('family'),
                'mastery':{str(item.block_id):item.decision['level'] for item in items if item.block_id is not None},
                'reason':'related_concepts' if group else 'thematic_material' if stage.decision.get('thematic_material')
                else reasons.get(stage.block_id,'single_rule' if rules else 'question_practice'),
            }}
        if stage.decision.get('coaching'):
            initial={key:value for item in items for key,value in item.decision['coaching']['initial'].items()}
            observed={key:value for item in items for key,value in item.decision['coaching']['rules'].items()}
            decision=coaching_decision(decision,initial,observed,stage.decision['coaching']['timing'])
        output.append(Stage(stage.block_id,ids,[question for item in items for question in item.mistake_ids],decision))
    return output


def semantic_partitions(ids, assignments, facts, target):
    """Prefer fewer stages, avoid orphan questions and preserve rule boundaries within the budget."""
    best={len(ids):((0,0,0),None)}
    for start in range(len(ids)-1,-1,-1):
        possible=[]
        for end in range(min(start+target,len(ids)),start,-1):
            rules=list(dict.fromkeys(assignments[key] for key in ids[start:end]))
            chars=sum(facts[rule]['text_length'] for rule in rules)
            gallery=sum(facts[rule]['images'] for rule in rules)
            initial=sum(facts[rule]['images']>0 for rule in rules)
            # A long individual definition is still usable, with additional
            # artwork in the optional gallery.
            if len(rules)>1 and (chars>MAX_BLOCK_TEXT or gallery>MAX_GALLERY_IMAGES or initial>4):
                continue
            (singletons, count, breaks), _=best[end]
            cost=(singletons+(end-start==1),count+1,
                  breaks+int(end<len(ids) and assignments[ids[end-1]]==assignments[ids[end]]))
            possible.append((cost,end))
        best[start]=min(possible,key=lambda item:item[0])

    start=0
    while start<len(ids):
        _,end=best[start]
        yield ids[start:end]
        start=end


def semantic_blocks(stages, facts, families, *, strategy, reason):
    """Group the entire selection by reviewed concepts before sizing any stage."""
    by_rule={stage.block_id:stage for stage in stages}
    family_by_rule={}
    for family in families:
        for key in family['rules']:
            family_by_rule.setdefault(key,family)
    cohorts={}
    for index,stage in enumerate(stages):
        family=family_by_rule.get(stage.block_id)
        key=('family',tuple(family['rules'])) if family else ('stage',index)
        cohorts.setdefault(key,[]).append(stage)

    def build(items, ids, family, separation):
        lead=items[0]
        chosen=set(ids)
        assigned={str(question):item.block_id for item in items for question in item.question_ids if question in chosen}
        rules=list(dict.fromkeys(key for key in assigned.values() if key is not None))
        grouped=family if family and len(rules)>1 else None
        decision={**lead.decision,'strategy':strategy,'strategy_reason':reason,'planner_policy':SEMANTIC_POLICY,
            'curriculum':{
                'title':grouped['title'] if grouped else None,'group':grouped,'family':family,
                'rules':rules,'question_rules':assigned,
                'mastery':{str(item.block_id):item.decision['level'] for item in items if item.block_id is not None},
                'reason':'related_concepts' if grouped else 'thematic_material' if lead.decision.get('thematic_material')
                    else 'single_rule' if rules else 'question_practice',
                'separation':separation,
            }}
        if lead.decision.get('coaching'):
            initial={key:value for item in items for key,value in item.decision['coaching']['initial'].items()}
            current={key:value for item in items for key,value in item.decision['coaching']['rules'].items()}
            decision=coaching_decision(decision,initial,current,lead.decision['coaching']['timing'])
        mistakes=[key for item in items for key in item.mistake_ids if key in chosen]
        if 'learning_state' in decision:
            decision['learning_state']={**decision['learning_state'],'selected_size':len(ids),
                'size_reason':separation or ('related_concepts' if grouped else 'standard_volume'),
                'theory_reason':'no_reviewed_material' if decision['theory']=='none' else
                    'stable_accuracy' if decision['theory']=='brief' else 'checked_material',
                'priority_reason':'confirmed_errors' if mistakes else 'scheduled_review'}
        return Stage(rules[0] if rules else None,ids,mistakes,decision)

    output=[]
    for cohort in cohorts.values():
        family=family_by_rule.get(cohort[0].block_id)
        if len(cohort)==1:
            stage=cohort[0]
            parts=split_stage(stage.block_id,stage.question_ids,stage.mistake_ids,stage.decision)
            separation=None
            if len(parts)>1:
                separation=('separate_repeated_errors' if stage.decision.get('coaching',{}).get('state')=='difficult'
                            else 'separate_workload')
            output.extend(build([stage],part.question_ids,family,separation) for part in parts)
            continue
        included={stage.block_id for stage in cohort}
        ordered=[by_rule[key] for key in family['rules'] if key in included]
        focused=[stage for stage in ordered if stage.decision.get('coaching',{}).get('state')=='difficult']
        others=[stage for stage in ordered if stage not in focused]
        for stage in focused:
            output.extend(build([stage],part.question_ids,family,'separate_repeated_errors')
                          for part in split_stage(stage.block_id,stage.question_ids,stage.mistake_ids,stage.decision))
        if not others:
            continue
        assignments={key:stage.block_id for stage in others for key in stage.question_ids}
        target=MAX_BLOCK_QUESTIONS if all(stage.decision['level']=='high' for stage in others) else BLOCK_TARGET['neutral']
        parts=list(semantic_partitions(list(assignments),assignments,facts,target))
        for part in parts:
            included_rules={assignments[key] for key in part}
            output.append(build([stage for stage in others if stage.block_id in included_rules],part,family,
                                'separate_workload' if len(parts)>1 else 'separate_repeated_errors' if focused else None))
    return output


def combine_curriculum(stages, decision):
    """Restore the provenance of every question before repartitioning unstarted stages."""
    grouped=[curriculum(stage) for stage in stages]
    if not all(grouped):
        return decision
    return {**decision,'curriculum':{
        **grouped[0],
        'rules':list(dict.fromkeys(rule for group in grouped for rule in group['rules'])),
        'question_rules':{question:rule for group in grouped for question,rule in group['question_rules'].items()},
        'mastery':{rule:level for group in grouped for rule,level in group['mastery'].items()},
    }}


def stage_rules(plan):
    data=(plan['decision'] or {}).get('curriculum',{})
    mapping=data.get('question_rules',{})
    return {key:mapping.get(str(key),plan['block_id']) for key in plan['question_ids']}


def stage_identity(plan):
    """Use the persisted planner identity for thematic stages and the legacy FK otherwise."""
    material=(plan['decision'] or {}).get('thematic_material')
    return material['key'] if material else plan['block_id']


def trim_stage(stage, ids):
    data=curriculum(stage)
    assigned={str(key):data['question_rules'][str(key)] for key in ids}
    exact=list(dict.fromkeys(value for value in assigned.values() if value is not None))
    decision={**stage.decision,'curriculum':{**data,'question_rules':assigned,'rules':exact,
              'title':data['title'] if len(exact)>1 else None,'group':data['group'] if len(exact)>1 else None}}
    if decision.get('planner_policy')==SEMANTIC_POLICY and data['group'] and len(exact)==1:
        decision['curriculum'].update(reason='single_rule',separation='gradual_adjustment')
    if 'learning_state' in decision:
        decision['learning_state']={**decision['learning_state'],'selected_size':len(ids),'size_reason':'gradual_adjustment'}
    coach=decision['coaching']
    keys=list(dict.fromkeys(str(value) if value is not None else 'none' for value in assigned.values()))
    decision['curriculum']['mastery']={key:MASTERY_LEVEL[coach['rules'][key]['state']] for key in keys if key!='none'}
    decision=coaching_decision(decision,{key:coach['initial'][key] for key in keys},
        {key:coach['rules'][key] for key in keys},coach['timing'])
    return Stage(exact[0] if exact else None,ids,[key for key in ids if key in stage.mistake_ids],decision)


def revise_unstarted(future, observations, changed_rules, facts):
    """Regroup the untouched portion by the exact rule carried by each ID."""
    def family(stage):
        related=curriculum(stage).get('family')
        return tuple(related['rules']) if related else (stage.block_id,)

    output=[]
    for _, listed in groupby(future,key=family):
        cohort=list(listed)
        assignments={}
        initial, previous={},{}
        mistakes={key for stage in cohort for key in stage.mistake_ids}
        by_rule=defaultdict(list)
        for stage in cohort:
            coach=stage.decision['coaching']
            initial.update(coach['initial'])
            previous.update(coach['rules'])
            for key in stage.question_ids:
                identity=curriculum(stage)['question_rules'][str(key)]
                assignments[str(key)]=identity
                by_rule[identity].append(key)
        keys={identity:str(identity) if identity is not None else 'none' for identity in by_rule}
        current={key:update_knowledge(initial[key],observations.get(key,[])) for key in keys.values()}
        if not set(keys.values()) & changed_rules or all(
                current[key]['state']==previous[key]['state'] for key in keys.values()):
            output.extend(cohort)
            continue
        base={key:value for key,value in cohort[0].decision.items() if key not in ('volume_change','adaptation','behavior')}
        raw=[]
        for identity, ids in sorted(by_rule.items(),key=lambda item:(
                current[keys[item[0]]]['state']!='difficult', list(by_rule).index(item[0]))):
            key=keys[identity]
            decision=coaching_decision(base,{key:initial[key]},{key:current[key]},base['coaching']['timing'])
            raw.append(Stage(identity,ids,[key for key in ids if key in mistakes],decision))
        strategy={'strategy':base['strategy'],'reason':base['strategy_reason']}
        if base.get('planner_policy')==SEMANTIC_POLICY:
            saved_family=curriculum(cohort[0]).get('family')
            if saved_family and any(identity not in facts for identity in by_rule):
                output.extend(cohort)
                continue
            updated=semantic_blocks(raw,facts,[saved_family] if saved_family else [],**strategy)
        else:
            updated=compose_blocks([part for stage in raw for part in
                split_stage(stage.block_id,stage.question_ids,stage.mistake_ids,stage.decision)],facts,**strategy)
        old=len(cohort[0].question_ids)
        new=len(updated[0].question_ids)
        gradual=False
        if new > old+BLOCK_STEP:
            lead=updated.pop(0)
            size=old+BLOCK_STEP
            if new-size==1 and size>2:
                size-=1
            updated=[trim_stage(lead,lead.question_ids[:size]),trim_stage(lead,lead.question_ids[size:]),*updated]
            gradual=True
        elif new < old-BLOCK_STEP:
            previous_stage=cohort[0]
            keep=previous_stage.question_ids[:old-BLOCK_STEP]
            lead={**base,'coaching':{**base['coaching'],'initial':initial,'rules':current}}
            if base.get('planner_policy')==SEMANTIC_POLICY:
                lead['curriculum']={**base['curriculum'],'separation':'gradual_adjustment'}
            bridge=trim_stage(Stage(previous_stage.block_id,keep,previous_stage.mistake_ids,lead),keep)
            remaining=[]
            for stage in updated:
                ids=[key for key in stage.question_ids if key not in keep]
                if ids:
                    remaining.append(trim_stage(stage,ids))
            updated=[bridge,*remaining]
            gradual=True
        first=updated[0]
        change={'previous_size':old,'next_size':len(first.question_ids),'gradual':gradual}
        decision={**first.decision,'volume_change':change,'adaptation':{'reason':'knowledge_state_changed'}}
        if detail:=decision.get('learning_state'):
            decision['learning_state']={**detail,'size_reason':'knowledge_state_changed'}
        updated[0]=Stage(first.block_id,first.question_ids,first.mistake_ids,decision)
        if sorted(key for stage in updated for key in stage.question_ids)!=sorted(map(int,assignments)):
            raise ValueError('Review regrouping must keep every original question exactly once')
        output.extend(updated)
    return output


def adapt_blocks(future, block_id, answered, wrong):
    groups=defaultdict(list)
    for stage in future:
        groups[stage.block_id].append(stage)
    expanded=[Stage(stage.block_id,stage.question_ids,stage.mistake_ids,
                    combine_curriculum(groups[stage.block_id],stage.decision)) for stage in future]
    result=adapt_stages(expanded,block_id,answered,wrong)
    changed_group=result[0].block_id if result else None
    adjustment=None
    if result:
        old_size=len(groups[changed_group][0].question_ids)
        new_size=len(result[0].question_ids)
        if new_size!=old_size:
            adjustment={'previous_size':old_size,'next_size':new_size}
    stages=[]
    for stage in result:
        data=curriculum(stage)
        if not data:
            stages.append(stage)
            continue
        mapped={str(key):data['question_rules'][str(key)] for key in stage.question_ids}
        rules=list(dict.fromkeys(value for value in mapped.values() if value is not None))
        decision={**stage.decision,'curriculum':{**data,'rules':rules,'question_rules':mapped,
                  'title':data['title'] if len(rules)>1 else None}}
        if stage.block_id==changed_group:
            decision.pop('volume_change',None)
            if not stages and adjustment:
                decision['volume_change']=adjustment
        stages.append(Stage(stage.block_id,stage.question_ids,stage.mistake_ids,decision))
    return stages


def prediction_hints(predictor, eligible):
    """Optional ranking hint for a future validated provider. No model is configured."""
    if predictor is None or not eligible:
        return frozenset()
    try:
        if not predictor.validated:
            return frozenset()
        scores=predictor.predict(eligible)
        return frozenset(identity for identity in eligible if .8<=scores.get(identity,0)<=1)
    except Exception:
        # A failed/invalid optional prediction leaves deterministic selection intact.
        return frozenset()
