"""Inventory the current question bank and prepare unpublished adaptive-review candidates."""
import argparse
from collections import Counter, defaultdict
import csv
import json
import math
from pathlib import Path
import re
import sys
import unicodedata

from psycopg.types.json import Jsonb

from local_postgres import ROOT, ProjectPostgres

sys.path.insert(0, str(ROOT))
from backend.app.explanations import ExplanationStore, question_snapshots, text_sha
from backend.app.review_blocks import reviewed_groups, rule_workload
from backend.app.review_evidence import link_evidence
from backend.app.review_mapping import RULES_SQL, bank_questions, checked_clips, question_mapping, rule_artwork, video_records
from audit_bank_text import inventory

DEFAULT_OUT = ROOT/'database/generated/review-mapping-coverage'
OFFICIAL_AUDIT = ROOT/'database/generated/official-key-comparison/20261116/official-comparison.json'
METHOD = 'normative_retrieval_v1'
CONTROL_CASES = {
    (2233, 'n467'): (
        '9c8fbb5afd18e3de50f0d16e816e210cd92dde7d556a7a2e27ef642b389892fe',
        'c45f5fbade3da6894fb533a51a902eba848f03ed7f4ecec894e62886a57f410a',
        'Пункт 10.6 регулює відступ від крайнього положення під час повороту. Правильний варіант стосується закритого іншому водієві світлофора.'),
    (1702, 'n650'): (
        'd1f79707177deaaaae3d4d396f052f14f0bc4bc2542356c46917c113eaa4b1b4',
        '17886cd9561c8ac526999948d26ab0455f2c50e788e1f35d998be67a0060e78d',
        'Пункт 19.2 вимагає уникати засліплення попутних водіїв. Він не визначає порівняння бортів як момент перемикання фар.'),
    (520, 'n515'): (
        '8aa6ada6db311da6b851c4ef84e523535da7df23a7b7a390a8f7a8c13e013e5e',
        '4c997d8e4d66de71d4e9f1d54034391c0a9adb0bc6445e00e75866ee846ae2d2',
        'Пункт 12.8 також вимагає придатних умов і рішення, погодженого з поліцією. Встановлення знака саме по собі не вичерпує умови.'),
}
STOP = set('який яких якої якщо коли цього цьому можна може повинен повинні правила правил дорожнього руху даному наведених зображенні визначте указаних вказаних засобів засобу засоби засіб транспортних транспортного водій водія водієві потрібно дозволено заборонено відповідно правильні правильна відповіді відповідь'.split())
TOKEN = re.compile(r"[^\W\d_]+(?:[’'ʼ][^\W\d_]+)*", re.UNICODE)
REFERENCE = re.compile(r'(?:пункт\w*|пп\.|п\.)\s*(\d{1,2}(?:\.\d+){1,3})(?![\d.])', re.I)
POINT_IN_NOTE = re.compile(r'^\s*(\d{1,2}(?:\.\d+){1,3})\b')


def normalized(text):
    return unicodedata.normalize('NFC', text).casefold().replace('’', "'").replace('ʼ', "'")


def tokens(text):
    return {word for word in TOKEN.findall(normalized(text)) if len(word) >= 4 and word not in STOP}


def prepare_rules(rules):
    index, references = defaultdict(set), defaultdict(list)
    phrases = {}
    for identity, rule in rules.items():
        if rule['section_number']==1 and rule['number']=='1.10':
            # The introduction lists no actual definition.
            continue
        for word in tokens(rule['body']):
            index[word].add(identity)
        # A clause code has meaning in its own section. Sign numbers such as
        # 4.4 or 1.10 must never be mistaken for clauses 4.4 or 1.10.
        point = rule['number'] or ''
        if point.startswith(f"{rule['section_number']}.") and rule['section_number'] <= 32 and rule['block_kind']=='clause':
            references[point].append(identity)
        term, separator, _ = normalized(rule['body']).partition(' - ')
        if separator and rule['section_number']==1 and rule['block_kind']=='paragraph' and len(term.split())<=5:
            phrases[identity] = term
    return index, references, phrases


def propose(question, snapshot, explanation, rules, prepared, excluded=()):
    index, references, phrases = prepared
    prompt = tokens(snapshot['body'])
    answer_text = ' '.join(option['body'] for option in snapshot['options'] if option['is_correct'])
    answer = tokens(answer_text)
    explained = tokens(explanation)
    explicit = set(REFERENCE.findall(snapshot['body']+' '+explanation))
    if hit := POINT_IN_NOTE.match(explanation):
        explicit.add(hit[1])
    citations = {identity: ref for ref in sorted(explicit) for identity in references.get(ref, ())}
    input_text = normalized(snapshot['body']+' '+answer_text)
    hits = defaultdict(set)
    for word in prompt | answer | explained:
        for identity in index.get(word, ()):
            hits[identity].add(word)
    for identity in citations:
        hits.setdefault(identity,set())
    options = []
    for identity, words in hits.items():
        if identity in excluded:
            continue
        rule = rules[identity]
        in_section = question['exam_section']==rule['section_number']
        terms = phrases.get(identity)
        exact_term = bool(terms and re.search(r'(?<!\w)'+re.escape(terms)+r'(?!\w)',input_text))
        # A shorter definition embedded in the name of a more specific one
        # is not a definition match. This prevents "обмежена оглядовість"
        # from being treated as a literal reference to "оглядовість".
        if exact_term and (identity in citations or in_section):
            other_phrases = [phrase for phrase in phrases.values() if phrase.endswith(' '+terms)]
            without_longer = input_text
            for phrase in other_phrases:
                without_longer=without_longer.replace(phrase,' ')
            exact_term=bool(re.search(r'(?<!\w)'+re.escape(terms)+r'(?!\w)',without_longer))
        from_question, from_answer = words & prompt, words & answer
        from_explanation = words & explained
        citation = citations.get(identity)
        if not citation and not exact_term:
            # Outside the actual PDR exam sections, isolated vocabulary from
            # mechanics, law or first aid is weak evidence of a rule.
            if question['exam_section']>34 or not in_section:
                continue
            if len(from_question)<2 or len(from_answer|from_explanation)<2 or len(words)<3:
                continue
        if terms and not exact_term and not citation and any(
            phrase.endswith(' '+terms) and phrase in input_text for phrase in phrases.values()
        ):
            continue
        lexical = sum(1/math.log2(len(index[word])+1) for word in sorted(words))
        score = (6 if citation else 0)+(3 if exact_term else 0)+(1 if in_section else 0)+lexical
        caution = CONTROL_CASES.get((question['id'],rule['locator']))
        options.append((score, identity, {
            'citation':citation, 'same_section':in_section, 'exact_term':terms if exact_term else None,
            'question_words':sorted(from_question)[:8], 'key_words':sorted(from_answer)[:8],
            'explanation_words':sorted(from_explanation)[:8], 'score':round(score,3),
            'editorial_caution':caution[2] if caution and (snapshot['sha256'],rule['block_sha256'])==caution[:2] else None,
        }))
    options.sort(key=lambda row:(-row[0],row[1]))
    return [{'question_id':question['id'],'block_id':identity,'method':METHOD,'rank':rank,
             'question_sha256':snapshot['sha256'],'block_sha256':text_sha(rules[identity]['body']),'signals':signals,
             'locator':rules[identity]['locator'],'section_number':rules[identity]['section_number'],'number':rules[identity]['number']}
            for rank,(_,identity,signals) in enumerate(options[:3],1)]


def pdf_audit():
    if not OFFICIAL_AUDIT.is_file():
        return {}
    rows=json.loads(OFFICIAL_AUDIT.read_text(encoding='utf-8'))['rows']
    return {row['postgres_id']:row for row in rows}


def code_list(item, rules):
    rule=rules.get(item['block_id'],{})
    return {**item,**{key:rule.get(key) for key in ('locator','section_number','number','source_anchor','source_url','block_sha256')}}


def metrics(rows):
    def has(link_status, row):
        return any(link['status'] in link_status for link in row['links'])
    pending={'automatic','needs_review','editorial_reviewed'}
    return {
        'total':len(rows),
        'with_candidate':sum(has(pending,row) for row in rows),
        'candidate_links':sum(link['status'] in pending for row in rows for link in row['links']),
        'with_automatic_candidate':sum(has({'automatic'},row) for row in rows),
        'automatic_links':sum(link['status']=='automatic' for row in rows for link in row['links']),
        'automatic_proposals_generated':sum(len(row['automatic_proposals']) for row in rows),
        'confirmed_questions':sum(row['confirmed_count']>0 for row in rows),
        'confirmed_links':sum(row['confirmed_count'] for row in rows),
        'editorial_proof_questions':sum(row['editorial_proof_count']>0 for row in rows),
        'editorial_proof_links':sum(row['editorial_proof_count'] for row in rows),
        'needs_review':sum(row['needs_review'] for row in rows),
        'with_errors_and_pending':sum(row['needs_review'] and row['mistake_attempts']>0 for row in rows),
        'without_candidate':sum(not has(pending,row) for row in rows),
        'without_rule_or_candidate':sum(row['readiness']=='not_found' for row in rows),
        'editorial_no_direct_rule':sum(row['editorial_no_direct_rule'] for row in rows),
        'multiple_confirmed_rules':sum(row['confirmed_count']>1 for row in rows),
        'with_approved_rule_artwork':sum(bool(row['rule_illustrations']) for row in rows),
        'with_confirmed_question_artwork':sum(bool(row['explanation_illustrations']) for row in rows),
        'with_recorded_confirmed_video':sum(any(video['status']=='verified' for video in row['videos']) for row in rows),
        'with_live_video_recheck':0,
        'with_semantic_group':sum(bool(row['learning_groups']) for row in rows),
    }


def analyze(conn):
    revision = conn.execute('SELECT id,edition_date,source_url,source_sha256 FROM regulation_revision WHERE is_current').fetchone()
    release = conn.execute("""SELECT r.id,r.edition,r.source_url,d.sha256
        FROM bank_release r LEFT JOIN source_document d ON d.release_id=r.id AND d.kind='questions'
        WHERE r.id=(SELECT max(release_id) FROM practice_question) LIMIT 1""").fetchone()
    bank = bank_questions(conn)
    snapshots = question_snapshots(conn, [row['id'] for row in bank])
    frozen_questions,frozen_options,_ = inventory()
    keys = {row['question_id']:row['ordinal'] for row in frozen_options if row['is_correct']}
    if len(bank)!=2332 or len(snapshots)!=2332 or set(snapshots)!=set(frozen_questions):
        raise ValueError('Active PostgreSQL IDs differ from the frozen inventory of 2332 questions')
    if any(question['source_key']!=frozen_questions[identity]['source_key'] or question['body']!=frozen_questions[identity]['body']
           or [o['ordinal'] for o in question['options'] if o['is_correct']]!=[keys[identity]]
           for identity,question in snapshots.items()):
        raise ValueError('Bank key, question text or official source keys differ from the frozen release')
    reviews, editorial, decisions = link_evidence(conn,snapshots,snapshots)
    rules = {row['block_id']:{**row,'block_sha256':text_sha(row['body'])} for row in conn.execute(RULES_SQL)}
    prepared = prepare_rules(rules)
    artwork = rule_artwork(conn,rules,for_learning=True)
    videos = video_records(conn,snapshots)
    groups = list(reviewed_groups(rule_workload(conn,rules)))
    group_by_rule = {identity:group for group in groups for identity in group['rules']}
    mistakes={row['question_id']:row['count'] for row in conn.execute("""
        SELECT question_id,count(*) FROM learning_attempt WHERE NOT is_correct GROUP BY question_id
    """)}
    official_audit = pdf_audit()
    rows, proposals = [], []
    for question in bank:
        identity = question['id']
        snapshot = snapshots[identity]
        proof, edges, overrides = reviews.get(identity),editorial.get(identity,()),decisions.get(identity,())
        mapping = question_mapping(snapshot,proof,edges,overrides,())
        content = ExplanationStore.reviewed_content(conn,snapshot,None)
        explanation = (content.get('external') or {}).get('explanation_text') or '\n\n'.join(
            rule['application_text'] for rule in content.get('rules',[]) if rule['application_text'])
        uncertain = {row['block_id'] for row in mapping['links'] if row['status']=='excluded'}
        proposals_for_question = propose(question,snapshot,explanation,rules,prepared,uncertain) if not mapping['confirmed_count'] else []
        proposals.extend(proposals_for_question)
        mapping = question_mapping(snapshot,proof,edges,overrides,proposals_for_question)
        confirmed = {row['block_id']:rules[row['block_id']] for row in mapping['links']
                     if row['status']=='verified' and row['block_id'] in rules}
        public_artwork = [{
            **item,'block_id':block,'role':'rule_context' if index==0 else 'additional_rule_context',
        } for block in confirmed for index,item in enumerate(item for item in artwork.get(block,()) if item['url'])]
        exact_artwork = [{key:item[key] for key in ('id','block_id','title','source_url','copyright_holder','usage_permission','permission_url')}
                         for item in content.get('illustrations',[]) if item['block_id'] in confirmed]
        for index,item in enumerate(exact_artwork):
            item['role']='primary' if index==0 else 'additional'
        clips = checked_clips(conn,snapshot,confirmed,videos[identity])
        audit = official_audit.get(identity,{})
        if audit and audit['saved_ordinal']!=keys[identity]:
            raise ValueError(f"Official-key audit no longer matches ID {identity}")
        row = {**question,**mapping,'question_sha256':snapshot['sha256'],
               'editorial_status':proof['status'] if proof else None,
               'editorial_review':{key:proof[key] for key in ('reviewed_at','source_url','revision_id')} if proof else None,
               'editorial_provenance':{key:proof['evidence'].get(key) for key in ('method','reviewer','images_reviewed')} if proof else None,
               'options':snapshot['options'],'bank_correct_ordinal':keys[identity],
               'official_correct_ordinal':audit.get('official_ordinal'),
               'official_key_comparison':audit.get('status','unavailable'),
               'has_pdr_link':bool(confirmed),'has_explanation':bool(explanation),'explanation':explanation or None,
               'school_note':content.get('author_note'),'question_images':snapshot['images'],
               'explanation_illustrations':exact_artwork,'rule_illustrations':public_artwork,
               'videos':clips,'mistake_attempts':mistakes.get(identity,0),
               'links':[code_list(item,rules) for item in mapping['links']], 'automatic_proposals':proposals_for_question,
               'learning_groups':list(dict.fromkeys(group_by_rule[block]['title'] for block in confirmed if block in group_by_rule))}
        rows.append(row)
    group_counts = Counter((row['exam_section'],row['links'][0]['block_id']) for row in rows if row['confirmed_count'])
    for group in groups:
        group['eligible_exam_sections'] = sorted({row['exam_section'] for row in rows if all(
            group_counts[row['exam_section'],block] for block in group['rules'])})
        group['revision_id'] = revision['id']
        group['source_sha256'] = revision['source_sha256']
        group['locators'] = [rules[block]['locator'] for block in group['rules']]
    for row in rows:
        row['learning_groups']=[group['title'] for group in groups if row['confirmed_count'] and
                                row['links'][0]['block_id'] in group['rules'] and row['exam_section'] in group['eligible_exam_sections']]
    by_section,by_topic=defaultdict(list),defaultdict(list)
    for row in rows:
        by_section[row['exam_section']].append(row)
        by_topic[row['study_topic_code'] or row['topic_code']].append(row)
    report = {'regulation_revision':revision,'bank_release':release,'baseline_editorial_status':dict(Counter(row['editorial_status'] for row in rows)),
              'metrics':metrics(rows),'by_section':[{'section':section,'title':items[0]['section_title'] or items[0]['topic'],
                 'actual_pdr_section':items[0]['section_number'],**metrics(items)} for section,items in sorted(by_section.items())],
              'by_topic':[{'code':code,'title':items[0]['study_topic'],**metrics(items)} for code,items in sorted(by_topic.items())],
              'groups':groups,'false_positive_controls':[
                  {'id':row['id'],'source_key':row['source_key'],'locator':item['locator'],'score':item['signals']['score'],
                   'reason':item['signals']['editorial_caution']}
                  for row in rows for item in row['automatic_proposals'] if item['signals']['editorial_caution']]}
    return rows,proposals,report


def persist(conn, proposals, revision_id):
    current=conn.execute('SELECT id FROM regulation_revision WHERE is_current FOR SHARE').fetchone()
    if not current or current['id']!=revision_id:
        raise ValueError('The active edition changed during retrieval')
    conn.execute('DELETE FROM review_mapping_candidate WHERE revision_id=%s',(revision_id,))
    with conn.cursor() as cursor:
        cursor.executemany("""
            INSERT INTO review_mapping_candidate(question_id,block_id,revision_id,question_sha256,block_sha256,rank,method,signals)
            VALUES(%s,%s,%s,%s,%s,%s,%s,%s)
        """, [(p['question_id'],p['block_id'],revision_id,p['question_sha256'],p['block_sha256'],p['rank'],p['method'],Jsonb(p['signals']))
              for p in proposals])


METRIC_LABELS = {
    'total':'Усього запитань', 'with_candidate':'Мають хоча б одного кандидата', 'candidate_links':'Кандидатні зв’язки після об’єднання',
    'automatic_proposals_generated':'Згенеровані пропозиції, включно з перетинами з редакційними кандидатами',
    'automatic_links':'Зв’язки лише з автоматичного пошуку', 'confirmed_questions':'Мають теорію для навчання',
    'confirmed_links':'Зв’язки для навчання', 'needs_review':'Потребують ручної перевірки', 'with_errors_and_pending':'Є реальні помилки й потрібна перевірка',
    'without_candidate':'Без кандидатів, включно з підтвердженими', 'without_rule_or_candidate':'Без підтвердження і без кандидатів',
    'editorial_no_direct_rule':'Наявний редакційний висновок про відсутність прямого правила',
    'multiple_confirmed_rules':'Декілька підтверджених правил', 'with_approved_rule_artwork':'Є схвалена ілюстрація правила',
    'with_confirmed_question_artwork':'Є підтверджений добір ілюстрацій для запитання',
    'with_recorded_confirmed_video':'Є відео з чинним записом змістової перевірки й таймкодів',
    'with_live_video_recheck':'Повторно переглянуто відео в цьому запуску', 'with_semantic_group':'Можуть увійти до змістової групи',
}


def write_report(out, rows, report):
    out.mkdir(parents=True,exist_ok=True)
    for name,payload in [('inventory.json',rows),('coverage.json',report)]:
        (out/name).write_text(json.dumps(payload,ensure_ascii=False,indent=2,default=str)+'\n',encoding='utf-8')
    ordered = sorted((row for row in rows if row['needs_review']),key=lambda row:(
        row['mistake_attempts']==0,row['confirmed_count']>0,len(row['links'])<2,
        not any(video['status']!='verified' for video in row['videos']),-row['mistake_attempts'],row['id']))
    with (out/'quality-queue.csv').open('w',encoding='utf-8-sig',newline='') as stream:
        fields=['id','source_key','study_topic','readiness','mistake_attempts','confirmed_count','official_key_comparison','rationale']
        writer=csv.DictWriter(stream,fieldnames=fields,extrasaction='ignore')
        writer.writeheader()
        writer.writerows(ordered)
    result=report['metrics']
    lines=['# Покриття адаптивного повторення','',
           f"Редакція ПДР {report['regulation_revision']['edition_date']}. Облік за стабільними ідентифікаторами чинного банку.",
           '', '| Показник | Кількість |','|---|---:|']
    lines.extend(f'| {label} | {result[key]} |' for key,label in METRIC_LABELS.items())
    lines += ['', 'Підтвердження ґрунтується на чинних редакційних доказах та адміністративних рішеннях. Автоматичні пропозиції лишаються кандидатами. Записи перегляду відео звірено з хешами, прив’язками й метаданими. Живий перегляд кожного фрагмента в цьому запуску не проводився.',
              '', '## За розділами банку', '',
              '| Розділ банку | Усього | Мають кандидата | Підтверджено | На перевірку | Без правила і кандидата |',
              '|---|---:|---:|---:|---:|---:|']
    for row in report['by_section']:
        lines.append(f"| {row['section']} · {row['title']} | {row['total']} | {row['with_candidate']} | {row['confirmed_questions']} | {row['needs_review']} | {row['without_rule_or_candidate']} |")
    lines += ['', '## За навчальними темами', '',
              '| Тема | Усього | Мають кандидата | Підтверджено | На перевірку | Без правила і кандидата |',
              '|---|---:|---:|---:|---:|---:|']
    for row in report['by_topic']:
        lines.append(f"| {row['code']} · {row['title']} | {row['total']} | {row['with_candidate']} | {row['confirmed_questions']} | {row['needs_review']} | {row['without_rule_or_candidate']} |")
    lines += ['', '## Змістові групи','']
    for group in report['groups']:
        lines.append(f"- **{group['title']}**. {group['rationale']} Розділи банку з обома перевіреними правилами: {', '.join(map(str,group['eligible_exam_sections']))}.")
    lines += ['', '## Контроль хибних або недостатніх зіставлень','']
    for finding in report['false_positive_controls']:
        lines.append(f"- **{finding['source_key']} (ID {finding['id']})** · {finding['locator']} · оцінка пошуку {finding['score']}. {finding['reason']}")
    (out/'coverage.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out',type=Path,default=DEFAULT_OUT)
    parser.add_argument('--publish-candidates',action='store_true',help='Replace only unpublished candidates in the verified loopback database')
    args=parser.parse_args()
    with ProjectPostgres().connect() as conn,conn.transaction():
        conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ'+('' if args.publish_candidates else ' READ ONLY'))
        rows,proposals,report=analyze(conn)
        if args.publish_candidates:
            persist(conn,proposals,report['regulation_revision']['id'])
    write_report(args.out,rows,report)
    print(json.dumps(report['metrics'],ensure_ascii=False))
