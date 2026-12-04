"""Explainable stage selection for the reviewed PDR pilot."""
from dataclasses import dataclass

ANALYTICAL_VERSION = 'analytical-v1'
ADAPTIVE_VERSION = 'adaptive-v1'
BLOCK_POLICY = 'adaptive-blocks-v2'
BLOCK_TARGET = {'neutral': 7, 'difficult': 3, 'confident': 8}
BLOCK_STEP = 2
QUESTION_LIMIT = 20
TARGET = {'low': 3, 'medium': 4, 'high': 6}
STAGE_LIMITS = {'low': 3, 'medium': 5, 'high': 7}
PRIORITY = {'low': 0, 'medium': 1, 'high': 2}


@dataclass(frozen=True)
class Stage:
    block_id: int | None
    question_ids: list[int]
    mistake_ids: list[int]
    decision: dict


def assess(rows, day, has_read, last_seen_day, reviews, topics, exams):
    answered = [row for row in rows if row['attempt_count']]
    correct = sum(row['correct_count'] for row in answered)
    wrong = sum(row['mistake_count'] for row in answered)
    errors = [row for row in answered if row['latest_correct'] is False]
    repeated = sum(row['mistake_count'] >= 2 for row in errors)
    latest_correct = len(answered) - len(errors)
    accuracy = correct / (correct + wrong) if answered else None
    last_study = max(
        [row['latest_study_day'] for row in answered] + ([last_seen_day] if last_seen_day else []),
        default=None,
    )
    days_since = max(0, (day - last_study).days) if last_study else None
    last_review = reviews[0] if reviews else None
    if repeated or (len(answered) >= 2 and len(errors) * 2 >= len(answered)):
        level, reason = 'low', 'repeated_errors' if repeated else 'many_errors'
    elif last_review and last_review['wrong'] * 2 >= last_review['answered']:
        level, reason = 'low', 'recent_review_errors'
    elif (len(answered) >= 3 and not errors and accuracy >= .85
          and (not last_review or not last_review['wrong'])
          and days_since is not None and days_since < 30):
        level, reason = 'high', 'stable_correct'
    elif not answered:
        level, reason = 'medium', 'theory_seen'
    elif days_since is not None and days_since >= 30:
        level, reason = 'medium', 'older_practice'
    else:
        level, reason = 'medium', 'reinforce'
    return {
        'level': level, 'reason': reason, 'target': TARGET[level],
        'theory': 'brief' if level == 'high' else 'full',
        'evidence': {
            'linked': len(rows), 'answered': len(answered), 'correct_once': sum(r['correct_count'] > 0 for r in answered),
            'correct': correct, 'wrong': wrong, 'accuracy': accuracy, 'current_errors': len(errors),
            'latest_correct': latest_correct,
            'repeated_errors': repeated, 'days_since_study': days_since,
            'theory_seen': has_read, 'last_reviews': reviews, 'topics': topics, 'exams': exams,
        },
    }


def question_order(row, timing_hints):
    # Timing can only break a tie between already detected current errors.
    error = row['latest_correct'] is False
    return (not error, -row['mistake_count'] if error else 0, not (error and row['id'] in timing_hints),
            not bool(row['attempt_count']), row['id'])


def block_knowledge(history, reviews):
    """Use distinct, recently answered questions of the exact verified rule."""
    recent = sorted(history, key=lambda row: (row['latest_answered_at'], row['latest_attempt_row']), reverse=True)[:12]
    count = len(recent)
    wrong = sum(not row['latest_correct'] for row in recent)
    repeated = sum(not row['latest_correct'] and row['mistake_count'] >= 2 for row in recent)
    days = len({row['latest_study_day'] for row in recent})
    failed_review = bool(reviews and reviews[0]['wrong'] >= 2 and 2*reviews[0]['wrong'] >= reviews[0]['answered'])
    accuracy = (count-wrong)/count if count else None
    if wrong >= 2 and repeated:
        state, reason = 'difficult','repeated_rule_errors'
    elif count >= 4 and wrong >= 2 and accuracy <= .60:
        state, reason = 'difficult','low_rule_accuracy'
    elif count >= 3 and wrong >= 1 and failed_review:
        state, reason = 'difficult','rule_review_errors'
    elif count >= 6 and days >= 2 and accuracy >= .85 and not failed_review:
        state, reason = 'confident','consistent_rule_accuracy'
    else:
        state, reason = 'neutral','insufficient_rule_history' if count < 4 else 'mixed_rule_evidence'
    return {'state':state,'reason':reason,'observed':count,'wrong':wrong,'repeated':repeated,'days':days,
            'accuracy':accuracy,'failed_review':failed_review}


def update_knowledge(initial, observations):
    """Change at completed block boundaries, with corroboration and recovery."""
    state, reason = initial['state'], initial['reason']
    good = good_answers = bad = 0
    for index,observed in enumerate(observations):
        count, wrong = observed['answered'], observed['wrong']
        recent = observations[max(0,index-1):index+1]
        known_errors = wrong and sum(item['wrong'] for item in recent)>=2 and any(item['repeated'] for item in recent)
        if observed['pair_error'] or (wrong >= 2 and 2*wrong >= count) or known_errors:
            bad += 1
            good = good_answers = 0
            if state == 'confident' and bad == 1:
                state, reason = 'neutral','conflicting_block_results'
            else:
                state, reason = 'difficult','paired_rule_errors' if observed['pair_error'] else 'block_errors'
        elif count >= 2 and not wrong:
            good += 1
            good_answers += count
            bad = 0
            if state == 'difficult' and good >= 2 and good_answers >= 4:
                state, reason = 'neutral','recovering_rule_accuracy'
                good = good_answers = 0
            elif state == 'neutral' and good >= 2 and good_answers >= 6:
                state, reason = 'confident','consistent_block_accuracy'
        elif wrong:
            good = good_answers = 0
    return {**initial,'state':state,'reason':reason,'observations':observations[-4:]}


def split_stage(block_id, questions, mistakes, decision):
    target = decision['target']
    maximum = decision['block_limit'] if 'block_limit' in decision else STAGE_LIMITS[decision.get('stage_level', decision['level'])]
    if decision.get('history_queue') and decision.get('adaptation', {}).get('reason') == 'difficult_stage':
        maximum = target
    minimum = 2  # Keep a meaningful final stage wherever the verified links allow.
    stages = []
    offset = 0
    remaining = len(questions)
    while remaining:
        size = min(remaining, target)
        if 0 < remaining - size < minimum:
            if remaining <= maximum:
                size = remaining
            elif remaining - minimum >= minimum:
                size = remaining - minimum
        ids = questions[offset:offset + size]
        stages.append(Stage(block_id, ids, [key for key in ids if key in mistakes], decision))
        offset += size
        remaining -= size
    return stages


def build_stages(candidates, timing_hints=frozenset()):
    ordered = sorted(candidates, key=lambda item: (
        PRIORITY[item['decision']['level']], -item['decision']['evidence']['repeated_errors'],
        -item['decision']['evidence']['current_errors'], item['due_on'],
        item['decision']['evidence']['topics']['accuracy'] if item['decision']['evidence']['topics']['accuracy'] is not None else 1,
        item['block_id'],
    ))
    pools = [(item, sorted(item['rows'], key=lambda row: question_order(row, timing_hints))) for item in ordered]
    choices = {item['block_id']: [] for item in ordered}
    seen = set()
    # Reserve a place for each rule before filling larger stages. A question
    # mapped to several rules is assigned to its first priority rule only.
    for _ in range(7):
        for item, pool in pools:
            if len(seen) >= QUESTION_LIMIT:
                break
            row = next((row for row in pool if row['id'] not in seen), None)
            if row:
                choices[item['block_id']].append(row)
                seen.add(row['id'])
    return [
        stage
        for item in ordered
        for stage in split_stage(
            item['block_id'], [row['id'] for row in choices[item['block_id']]],
            {row['id'] for row in choices[item['block_id']] if row['latest_correct'] is False}, item['decision'],
        )
    ]


def select_history_questions(candidates, adaptive, timing_hints=frozenset()):
    groups=sorted(candidates,key=lambda item:(
        not any(row['queue_kind']=='due_mistake' for row in item['rows']),
        -item['decision']['evidence']['repeated_errors'],item['due_on'],item['block_id'] or 0,
    ))
    # The former limit only applies to optional controls. The whole daily set
    # of due errors and scheduled follow-ups stays in the lesson.
    remaining=max(0,QUESTION_LIMIT-sum(row['queue_kind']!='control' for item in groups for row in item['rows']))
    stages=[]
    for item in groups:
        rows=sorted(item['rows'],key=lambda row:(
            {'due_mistake':0,'control':1,'due_reinforcement':2}[row['queue_kind']],
            question_order(row,timing_hints),
        ))
        controls=min(remaining,2)
        chosen=[]
        for row in rows:
            if row['queue_kind']=='control':
                if not controls:
                    continue
                controls-=1
                remaining-=1
            chosen.append(row)
        decision={**item['decision'],'history_queue':True}
        if not adaptive:
            decision.update(target=4,stage_level='medium',theory='full')
        if item['block_id'] is None:
            decision['theory']='none'
        if chosen:
            stages.append(Stage(item['block_id'],[row['id'] for row in chosen],
                [row['id'] for row in chosen if row['queue_kind']=='due_mistake'],decision))
    return stages


def adapt_stages(future, block_id, answered, wrong):
    if not future:
        return []
    groups = {}
    for stage in future:
        groups.setdefault(stage.block_id, []).append(stage)
    next_block = next(iter(groups))
    if wrong * 2 >= answered:
        # Prioritise another portion of the same rule, then known difficulties.
        next_block = block_id if block_id in groups else min(
            groups, key=lambda key: PRIORITY[groups[key][0].decision['level']],
        )
    elif not wrong and answered >= 3 and next_block == block_id:
        # A successful stage can move on to another rule with strong prior
        # evidence. The remaining questions of this rule stay in the lesson.
        next_block = next((key for key, stages in groups.items() if key != block_id
                           and stages[0].decision['level'] == 'high'), next_block)
    group = groups.pop(next_block)
    decision = group[0].decision
    level = decision['level']
    reason = 'strong_stage' if not wrong else 'mixed_stage' if wrong * 2 < answered else 'difficult_stage'
    if not wrong and answered >= 3 and level != 'low':
        target, stage_level = (7, 'high') if level == 'high' else (5, 'medium')
        theory = 'brief' if level == 'high' else 'full'
    elif wrong:
        target, stage_level = (2, 'low') if wrong * 2 >= answered or level == 'low' else (3, 'medium')
        theory = 'full'
    else:
        target, stage_level, theory = TARGET[level], level, decision['theory']
    changed = {
        **decision, 'target': target, 'stage_level': stage_level, 'theory': theory,
        'adaptation': {'reason': reason, 'from_rule': block_id, 'answered': answered, 'wrong': wrong},
    }
    if next_block is None:
        changed['theory']='none'
    ids = [key for stage in group for key in stage.question_ids]
    mistakes = {key for stage in group for key in stage.mistake_ids}
    return split_stage(next_block, ids, mistakes, changed) + [
        stage for stages in groups.values() for stage in stages
    ]
