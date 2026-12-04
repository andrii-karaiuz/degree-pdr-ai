"""Read-only inventory of subject domains and material suitable for review."""
import argparse
from collections import Counter, defaultdict
import csv
import json
from pathlib import Path
import re
import sys

from local_postgres import ROOT, ProjectPostgres

sys.path.insert(0,str(ROOT))
from audit_bank_text import inventory
from build_personal_review_map import pdf_audit
from backend.app.explanations import ExplanationStore, text_sha
from backend.app.media import ImageStore, ImageUnavailable
from backend.app.review_mapping import RULES_SQL, bank_questions, checked_clips, mapping_data, rule_artwork, video_records

OUTPUT = ROOT/'database/generated/domain-material-readiness'
SEMANTIC = ROOT/'database/generated/answer-key-audit/20261116/semantic/decisions.json'
GROUPS = Path(__file__).with_name('review_material_groups.json')
PENDING_LINKS = {'automatic','needs_review','editorial_reviewed'}
DOMAINS = {
    'pdr':'Правила дорожнього руху',
    'medicine':'Домедична допомога та медицина',
    'technical':'Будова, технічний стан та обслуговування ТЗ',
    'safety':'Основи керування та безпека руху',
    'legal':'Законодавство, відповідальність і документи',
    'transport':'Організація перевезень та робота водія',
}
TOPIC_BASE = {
    **dict.fromkeys(range(1,35),'pdr'),
    31:'technical',35:'safety',36:'legal',37:'medicine',38:'safety',39:'legal',
    40:'pdr',41:'technical',42:'legal',43:'safety',44:'pdr',45:'technical',46:'legal',47:'safety',
    48:'pdr',49:'technical',50:'legal',51:'safety',52:'transport',53:'technical',54:'transport',
    55:'safety',56:'pdr',57:'technical',58:'legal',59:'safety',60:'transport',61:'technical',62:'transport',63:'safety',
}
EXPLANATION_DOMAINS = {'pdr_rule':'pdr','medical':'medicine','technical':'technical','driving_safety':'safety','legal':'legal'}

# Explicit decisions where mixed bank titles obscure the learning objective.
MANUAL = {
    'medicine': {
        '37:28':('safety','Запитання вимірює вплив алкоголю на реакцію водія.'),
        '37:51':('pdr','Обов’язок водія після ДТП підтверджено пунктом 2.10.'),
    },
    'technical': {
        '31:3':('pdr','Перевіряє дозвіл на подальший рух, а несправність уже визначена.'),
        '31:4':('pdr','Потрібно визначити порядок дій при несправності під час руху.'),
        '31:9':('pdr','Запитання про умови заборони подальшого руху.'),
        '31:11':('pdr','Перевіряє заборону подальшого руху за конкретних погодних умов.'),
        '31:18':('pdr','Перевіряє заборону подальшого руху за конкретних погодних умов.'),
        '41:1':('pdr','Визначення мотоцикла у ПДР.'),
        '41:2':('pdr','Визначення мопеда у ПДР.'),
        '41:4':('safety','Поведінка завантаженого мотоцикла під час гальмування.'),
        '41:8':('technical','Складові відповіді описують технічні засоби стабілізації переднього колеса.'),
        '41:13':('safety','Динаміка мотоцикла під час гальмування.'),
        '45:1':('pdr','Визначення недостатньої видимості.'),
        '45:2':('pdr','Значення вимоги «дати дорогу».'),
        '45:3':('pdr','Визначення перехрестя.'),
        '45:4':('pdr','Значення терміна видимості в напрямку руху.'),
        '45:6':('legal','Обсяг права керування за категорією В.'),
        '49:1':('legal','Запитання про право перевезення вантажу.'),
        '49:55':('pdr','Нормативне визначення автопоїзда.'),
        '53:1':('legal','Обсяг права керування за пасажирською категорією.'),
        '53:14':('legal','Межі категорії D1.'),
        '53:15':('pdr','Нормативне визначення маршрутного транспортного засобу.'),
        '53:45':('pdr','Нормативне визначення автопоїзда.'),
        '57:1':('legal','Межі категорії ВЕ.'),
        '57:4':('pdr','Визначення недостатньої видимості.'),
        '57:5':('pdr','Значення терміна видимості в напрямку руху.'),
        '61:4':('safety','Дії водія під час несправності у русі.'),
        '61:5':('transport','Посадова заборона для водія міського електротранспорту.'),
    },
    'transport': {
        '52:32':('legal','Межі категорії D1.'),
        '52:48':('safety','Ситуаційне прогнозування обмеженого огляду інших учасників.'),
        '52:49':('technical','Вибір опорної точки для домкрата.'),
        '52:59':('transport','Визначення контрольного пристрою в регулюванні роботи водія.'),
        '54:11':('transport','Окрема вимога до перевезення вантажу пасажирським ТЗ.'),
        '54:12':('legal','Потрібна категорія посвідчення.'),
        '54:14':('technical','Комплектність автобуса противідкатними упорами.'),
        '54:15':('technical','Допустимий технічний стан шин автобуса.'),
        '54:16':('legal','Документальне підтвердження технічного контролю.'),
        '54:17':('legal','Періодичність обов’язкового технічного контролю.'),
        '54:20':('safety','Безпека евакуації пасажирів.'),
        '54:21':('pdr','Обов’язки після ДТП, а не клінічний алгоритм.'),
        '54:22':('pdr','Встановлення попереджувального знака після ДТП.'),
        '54:35':('pdr','Встановлення попереджувального знака після ДТП.'),
        '54:36':('safety','Евакуація людей при заблокованих дверях.'),
        '62:12':('pdr','Обов’язки після ДТП, а не клінічний алгоритм.'),
        '62:13':('pdr','Обов’язки після ДТП, а не клінічний алгоритм.'),
        '62:14':('safety','Безпека евакуації пасажирів.'),
        '62:15':('safety','Безпека евакуації пасажирів.'),
    },
    'pdr': {
        '2:6':('legal','Повноваження посадової особи щодо медогляду.'),
        '2:13':('legal','Права водія під час перевірки.'),
        '2:14':('legal','Право на оскарження дій поліцейського.'),
        '2:20':('legal','Права водія під час перевірки та оскарження.'),
        '2:24':('legal','Правові підстави огляду транспортного засобу.'),
        '2:32':('legal','Права власника транспортного засобу.'),
        '48:86':('safety','Наслідок перекриття сигналу габаритним автомобілем.'),
    },
    'safety': {
        '55:5':('pdr','Обов’язки водія автобуса після ДТП із постраждалими.'),
        '63:4':('transport','Обслуговування пасажирів і продаж квитків.'),
        '63:5':('transport','Обслуговування пасажирів і продаж квитків.'),
        '63:8':('transport','Передрейсова перевірка справності транспорту та стану салону.'),
        '63:9':('transport','Передрейсова перевірка справності транспорту та стану салону.'),
        '63:10':('transport','Перевірки водія перед виходом на маршрут.'),
        '63:11':('transport','Перевірки водія перед виходом на маршрут.'),
    },
    'legal': {
        '46:1':('legal','Загальні умови правомірного відступу від вимог.'),
        '50:2':('pdr','Встановлення попереджувального знака після ДТП.'),
        '50:4':('pdr','Встановлення попереджувального знака після ДТП.'),
        '50:5':('pdr','Обов’язки учасника ДТП, а не клінічна допомога.'),
        '58:2':('pdr','Умови заборони продовжувати рух зі зчепленням.'),
    },
}
OVERRIDES = {key:(base,domain,reason) for base,rows in MANUAL.items() for key,(domain,reason) in rows.items()}
MIXED_CASES = {
    '35:76':'Тиск у шинах є технічним чинником, гальмівний шлях належить до безпеки керування.',
    '38:6':'Є перетин дорожньої вимоги й техніки безпечного виходу з автомобіля.',
    '54:28':'Ключ одночасно вимагає знання ПДР і правил технічної експлуатації автобуса.',
    '60:16':'Ключ одночасно вимагає знання ПДР і правил технічної експлуатації трамвая.',
    '60:17':'Ключ одночасно вимагає знання ПДР і правил технічної експлуатації тролейбуса.',
}

# Match distinct learning objectives. Distractors may record an overlap but
# never decide the primary domain on their own.
SIGNATURES = {
    'legal': re.compile(r'оскаржен|адміністративн.{0,22}(?:затриман|відповідальн|правопорушен)|'
        r'суд(?:ом|у)?\b|реєстрац\w+ (?:причеп|транспортн)|посвідченн\w+ воді|'
        r'документ\w*.{0,32}(?:пред.яв|при собі)|з якого віку.{0,38}(?:право|керуван)|'
        r'право на керування.{0,58}категорі|позбавл\w+ права керування|'
        r'європротокол|страхов\w+ (?:поліс|відшкодуван|виплат)|державн\w+ технічн\w+ контрол',re.I),
    'transport': re.compile(r'тахограф|робоч\w+ (?:час|змін)|щоденн\w+ (?:відпочин|час перебування за кермом)|'
        r'щотижнев\w+ відпочин|тривалість.{0,30}(?:керування|відпочинку)|'
        r'харчування.{0,30}робоч|букв\w+ рейс\w+|графік\w* руху|розклад\w* руху|'
        r'найменування.{0,18}зупин|продавати.{0,25}квитк|автобусн\w+ маршрут\w*.{0,35}(?:км|протяжністю)|'
        r'перевізник|допускаються резиденти|перерв\w+ (?:для відпочинку|і харчування)',re.I),
    'technical': re.compile(r'як називається.{0,12}(?:вузол|прилад)|для чого.{0,45}(?:систем|стартер|диференціал|клапан|муфта|ресивер)|'
        r'газорозподільн|пневматичн\w+ (?:гальм|привод)|кривошипно|ресивер|'
        r'гальмівн\w+ (?:камер|колодк|рідин)|тип\w* шин|'
        r'індикатор|клем\w* (?:від |акумулятор)|гідравлічн\w+ домкрат|домкрат|'
        r'моторн\w+ олив|оливн\w+ фільтр|зазор\w*|поточн\w+ ремонт|'
        r'тиск\w* (?:повітря )?в шинах|балансуван|протектор|'
        r'охолодж\w+ рідин|система охолодж|муфта зчеплення|зчеплення.{0,20}педал',re.I),
    'medicine': re.compile(r'серцево[ -]легенев|реанімаці|непритомн|інсульт|домедичн\w+ допомог|'
        r'перелом|термічн\w+ опік|кровотеч|поранен|травм\w+ (?:голови|хребта|черев)|'
        r'харчов\w+ отруєн|стенокарді',re.I),
    'safety': re.compile(r'гальмівн\w+ шлях|занос|час реакції|зосереджен|засліплен|сліп\w+ зон|'
        r'блокуван.{0,20}коліс|акваплануван|уваг\w* водія|втом[аиі]|найбезпечніш|'
        r'поле зору|перекидан|траєкторі.{0,25}поворот|перекрива.{0,24}огляд|заблокован\w+ двер',re.I),
    'pdr': re.compile(r'правил\w* дорожнього руху|дорожн\w+ знак|(?:поступитися|дати) дорогу|'
        r'дозволено (?:рух|поворот)|максимальн\w+ швидкіст|'
        r'за як\w+ (?:з умов |умов )?дозволяє?ться експлуатація|знак аварійної зупинки|'
        r'під терміном|розпізнавальн\w+ знак|розмітк|перехрест\w* вважається|'
        r'переваг\w* у русі',re.I),
}
OUTSIDE_PDR = {'medicine','technical','legal','transport','safety'}
OPTION_REFERENCE = re.compile(r'^(?:(?:правильні )?відповіді(?:,? зазначені в (?:пунктах?|відповідях))?|'
                              r'(?:виконати )?дії,? (?:зазначені|перелічені) в пунктах)\s*'
                              r'([1-9](?:\s*(?:,|і|й|та)\s*[1-9])+)',re.I)
ALL_PRECEDING = re.compile(r'^(?:усі|всі|обидв[іа]) (?:відповіді|варіанти)(?!\s+(?:не\b|неправильн))|'
                           r'^(?:усе|все)(?:,)? (?:перелічене|перераховане|вищеперелічене|вищеперераховане)|'
                           r'^(?:усі|всі)(?:,)? (?:перелічені|перераховані|наведені) (?:вище\s*)?'
                           r'(?:варіанти|відповіді)',re.I)


def answer_content(options):
    answer=next(option for option in options if option['is_correct'])
    text=answer['body'].strip()
    if match:=OPTION_REFERENCE.match(text):
        refs={int(value) for value in re.findall('[1-9]',match[1])}
    elif ALL_PRECEDING.match(text):
        refs={option['ordinal'] for option in options if option['ordinal']<answer['ordinal']}
    else:
        refs=set()
    selected=[option for option in options if option['ordinal'] in refs or option['is_correct']]
    rejected=[option for option in options if option not in selected]
    return (' '.join(option['body'] for option in selected),
            ' '.join(option['body'] for option in rejected),[option['ordinal'] for option in selected])


def subject(question, publication, accepted):
    stem=question['body']
    correct,distractors,solution=answer_content(question['options'])
    base=TOPIC_BASE[question['exam_section']]
    exact=EXPLANATION_DOMAINS.get(publication.get('external',{}).get('explanation_type'))
    explanation=publication.get('external',{}).get('explanation_text','')
    signatures={key:{'question':bool(rgx.search(stem)),'key':bool(rgx.search(correct)),
                     'distractors':bool(rgx.search(distractors)),'explanation':bool(rgx.search(explanation))}
                for key,rgx in SIGNATURES.items()}
    weight={key:3*signals['question']+2*signals['key'] for key,signals in signatures.items()}
    # Citing PDR in a practical explanation does not redefine the skill.
    # Clinical mention inside the legal description of an accident isn't a
    # medical learning objective either.
    certain=OVERRIDES.get(question['source_key'])
    if certain:
        if certain[0]!=base:
            raise ValueError(f"Subject override has the wrong source topic: {question['source_key']}")
        primary,reason=certain[1:]
        method='individual_content_review'
    elif base=='medicine':
        primary,reason,method=base,'Потрібно розпізнати стан або дію домедичної допомоги.','medical_topic_and_content'
    elif question['exam_section'] in (36,39):
        primary,reason,method='legal','Перевіряється юридична процедура або оформлення ДТП.','legal_topic_and_content'
    elif base=='technical' and accepted and all(link['section_number'] in (30,31) for link in accepted):
        primary,reason,method=base,'Критерій технічного стану або комплектності підтверджено ПДР.','technical_compliance'
    elif weight['transport']>=3 and (exact=='legal' or base in ('transport','legal') or not accepted):
        primary,reason,method='transport','Запитання про організацію перевезень, робочий режим або контроль роботи.','transport_objective'
    elif weight['legal']>=3 and (weight['pdr']<3 or exact=='legal') and weight['transport']<3:
        primary,reason,method='legal','Формальний допуск, документи, правова процедура або відповідальність.','legal_objective'
    elif exact in OUTSIDE_PDR and (question['exam_section']>=35 or exact==base):
        primary,reason,method=exact,'Предмет запитання підтримує чинне пояснення з указаним джерелом.','explanation_and_content'
    elif accepted and (base in ('transport','legal') and (weight['pdr']>=3 or weight[base]==0)):
        primary,reason,method='pdr','Є підтверджена відповідь за ПДР, а запитання стосується дії на дорозі.','specific_rule'
    elif base in ('transport','legal','safety','technical') and weight['pdr']>=3 and weight[base]==0 and (
            accepted or exact=='pdr'):
        primary,reason,method='pdr','Формулювання і джерело вказують на конкретну дорожню вимогу.','specific_rule'
    elif base in ('pdr','transport','safety') and question['exam_section']>=35 and weight['technical']>=3 and not accepted:
        primary,reason,method='technical','Потрібно знати вузол, несправність або обслуговування ТЗ.','technical_objective'
    elif base=='pdr' and question['exam_section']>=35 and weight['safety']>=3 and not accepted:
        primary,reason,method='safety','Перевіряється оцінка ризику або прийом керування.','safety_objective'
    else:
        primary,reason,method=base,'Основний зміст визначено за завданням, ключем і контекстом теми.','content_with_topic_context'
    secondary={key for key,score in weight.items() if key!=primary and score>=5}
    # Broad mention of care in an accident does not make the procedure
    # medical theory. Preserve it as a secondary domain only for actual aid.
    if primary!='medicine' and not (signatures['medicine']['key'] and re.search(r'домедичн',correct,re.I)):
        secondary.discard('medicine')
    if exact and exact!=primary:
        secondary.add(exact)
    if accepted and primary!='pdr':
        secondary.add('pdr')
    if certain and base!=primary:
        secondary.add(base)
    if re.search(r'несправн|технічн\w+ стан',stem,re.I) and primary=='pdr':
        secondary.add('technical')
    competing={key for key,score in weight.items() if key not in (primary,'medicine') and score>=5}
    flag=MIXED_CASES.get(question['source_key'])
    ambiguous=bool(flag) or (not certain and bool(competing) and (weight[primary]>=3 or method=='content_with_topic_context'))
    if ambiguous:
        reason+=' '+(flag or 'У формулюванні та ключі є сильні ознаки іншої області.')
    if flag:
        secondary.update(key for key,value in signatures.items() if key!=primary and (value['question'] or value['key']))
    return {'primary':primary,'secondary':sorted(secondary),'needs_review':ambiguous,'reason':reason,'method':method,
            'solution_ordinals':solution,'signals':{key:value for key,value in signatures.items() if any(value.values())}}


def cached_editorial(conn, source):
    if not source.is_file():
        return {},'unavailable'
    ledger=json.loads(source.read_text(encoding='utf-8'))
    result={}
    for row in conn.execute("""SELECT q.id,q.source_key,r.payload FROM practice_question q
        JOIN bank_record_review r ON r.release_id=q.release_id AND r.source_key=q.source_key"""):
        item=ledger.get(row['source_key'])
        if not item:
            continue
        exact=text_sha(json.dumps(row['payload'],sort_keys=True,ensure_ascii=False))==item['question_record_sha256']
        result[row['id']]={key:item[key] for key in ('status','basis','saved_key','proposed_key')}
        result[row['id']]['matches_current_record']=exact and item.get('all_options_read') is True
    return result,'available'


def picture_status(conn,snapshots):
    ids={image['id'] for row in snapshots.values() for image in row['images']}
    assets=ImageStore(ROOT/'database/generated')
    verified=set()
    for row in conn.execute('SELECT id,local_path,sha256 FROM media_asset WHERE id=ANY(%s)',(sorted(ids),)):
        try:
            assets.read(row)
        except ImageUnavailable:
            continue
        verified.add(row['id'])
    return verified


def lecture_inventory(conn):
    result={}
    private=defaultdict(list)
    for row in conn.execute("""SELECT v.id,v.title,v.youtube_id,v.embedding_status,
        (SELECT count(*) FROM lecture_chapter c WHERE c.video_id=v.id AND c.review_status='verified') AS navigation_chapters
        FROM video_lecture v WHERE v.id IN (24,25,26) ORDER BY v.id"""):
        folder=ROOT/'database/generated/video-transcripts'/row['youtube_id']
        file=folder/'editorial-plan.json'
        fragments=json.loads(file.read_text(encoding='utf-8'))['fragments'] if file.is_file() else []
        result[row['id']]={**row,'catalogue_url':f"#theory/video/{row['id']}",
                           'editorial_fragment_counts':dict(Counter(item['status'] for item in fragments)),
                           'local_draft_ledger_available':file.is_file()}
        for item in fragments:
            for key in item.get('question_reviews',{}):
                if item['status']=='candidate':
                    private[key].append({'clip_id':item['id'],'video_id':row['id'],'title':item['title'],
                        'start_seconds':item['start_seconds'],'end_seconds':item['end_seconds'],'status':'editorial_candidate'})
    return result,private


def strict_normative_need(question,classification,accepted,review):
    domain=classification['primary']
    if domain=='medicine':
        return 'not_needed'
    if accepted:
        return 'has_direct_rule'
    if domain=='pdr' or question['exam_section']==31:
        return 'direct_rule_pending'
    if domain=='legal' and question['exam_section'] in (2,44,45,50,54,57,58,62) and re.search(
            r'посвідчен|категорі|перед.яв|при собі|документ',question['body'],re.I):
        return 'direct_rule_pending' if not review else 'check_applicability'
    if classification['needs_review'] and 'pdr' in classification['secondary']:
        return 'check_applicability'
    return 'not_needed'


def check_baseline(bank,snapshots):
    original,options,_=inventory()
    expected=defaultdict(list)
    for option in options:
        expected[option['question_id']].append({field:option[field] for field in ('ordinal','body','is_correct')})
    if len(bank)!=2332 or len(snapshots)!=2332 or set(snapshots)!=set(original):
        raise ValueError('The current PostgreSQL practice IDs do not match the frozen 2332-question bank')
    for identity,snapshot in snapshots.items():
        if (snapshot['source_key']!=original[identity]['source_key'] or snapshot['body']!=original[identity]['body']
                or snapshot['options']!=sorted(expected[identity],key=lambda option:option['ordinal'])
                or sum(option['is_correct'] for option in snapshot['options'])!=1):
            raise ValueError(f'Bank or answer drift at question {identity}')


def audit(conn,semantic_file):
    bank=bank_questions(conn)
    snapshots, reviews, mappings=mapping_data(conn,bank)
    check_baseline(bank,snapshots)
    official=pdf_audit()
    prior,prior_status=cached_editorial(conn,semantic_file)
    lectures,private_clips=lecture_inventory(conn)
    rules={row['block_id']:row for row in conn.execute(RULES_SQL)}
    approval=rule_artwork(conn,rules,for_learning=True)
    pictures=picture_status(conn,snapshots)
    footage=video_records(conn,snapshots)
    explanations={row['question_id']:row for row in conn.execute("""SELECT question_id,explanation_type,content_group,
        source_title,source_url,source_section,source_date,source_checked_at,review_status,question_sha256,
        evidence->>'method' AS review_method,evidence->>'source_sha256' AS source_sha256,expert_required,
        coalesce(length(trim(expert_reviewed_by)),0)>0 AS expert_review_recorded
        FROM question_explanation""")}
    revision=conn.execute('SELECT id,edition_date,source_url,source_sha256 FROM regulation_revision WHERE is_current').fetchone()
    source_documents=conn.execute("""SELECT kind,url,sha256 FROM source_document
        WHERE release_id=(SELECT max(release_id) FROM practice_question) ORDER BY kind""").fetchall()
    rows=[]
    for question in bank:
        identity=question['id']
        snapshot=snapshots[identity]
        mapping=mappings[identity]
        publication=ExplanationStore.reviewed_content(conn,snapshot,None)
        verified_rule_ids={link['block_id'] for link in mapping['links'] if link['status']=='verified'}
        rule_links=[{**link,**{key:rules[link['block_id']][key] for key in ('locator','number','section_number','source_anchor')}}
                    for link in mapping['links'] if link['block_id'] in rules]
        accepted=[link for link in rule_links if link['status']=='verified']
        record={**question,'options':snapshot['options'],'question_sha256':snapshot['sha256']}
        domain=subject(record,publication,accepted)
        explanation=explanations.get(identity)
        published=publication.get('external')
        rule_explanations=[{'block_id':rule['block_id'],'text':rule['application_text']} for rule in publication['rules']
                           if rule['application_text']]
        previous=prior.get(identity)
        original_key=next(option['ordinal'] for option in snapshot['options'] if option['is_correct'])
        pdf=official.get(identity,{})
        if pdf and pdf['saved_ordinal']!=original_key:
            raise ValueError(f'Official comparison needs refresh for {identity}')
        active_risk=previous['status'] if previous and previous['matches_current_record'] else None
        scope=strict_normative_need(record,domain,accepted,reviews.get(identity,{}).get('status')=='no_direct_rule')
        has_explanation=bool((published or {}).get('explanation_text') or rule_explanations)
        missing_pictures=any(item['id'] not in pictures for item in snapshot['images'])
        if missing_pictures:
            readiness,why='D','Не підтверджено доступність зображення із запитання.'
        elif pdf.get('status')=='mismatch':
            readiness,why='D','Існує розбіжність із ключем офіційного PDF.'
        elif active_risk in ('obsolete_content','confirmed_key_error'):
            readiness,why='D','Попередня змістова перевірка позначила чинну редакцію запитання як спірну.'
        elif active_risk=='requires_expert':
            readiness,why='D','Є конкретне невирішене змістове зауваження, яке потребує перевірки.'
        elif verified_rule_ids and scope=='has_direct_rule':
            readiness,why='A','Збережені редакційні докази пов’язують запитання з чинним пунктом ПДР.'
        elif has_explanation:
            readiness,why='C','Є пояснення після відповіді, а доказів готовності окремого матеріалу поки бракує.'
        else:
            readiness,why='D','Немає доступного пояснення або підтвердженої теорії.'
        rows.append({
            **record,'subject':domain,'readiness':readiness,'reason':why,'pdr_applicability':scope,
            'bank_correct_ordinal':original_key,'official_correct_ordinal':pdf.get('official_ordinal'),
            'official_key_status':pdf.get('status','comparison_unavailable'),
            'normative_links':rule_links,'confirmed_count':mapping['confirmed_count'],
            'candidate_count':sum(link['status'] in PENDING_LINKS for link in mapping['links']),
            'editorial_rule_status':(reviews.get(identity) or {}).get('status'),
            'semantic_audit':previous,'explanation_available':has_explanation,'explanation_record':explanation,
            'published_explanation':published,'normative_explanations':rule_explanations,
            'school_note':publication.get('author_note'),
            'question_images':[{**image,'available':image['id'] in pictures} for image in snapshot['images']],
            'verified_question_illustrations':[{key:value for key,value in art.items() if key!='url'}
                for art in publication.get('illustrations',[]) if art['block_id'] in verified_rule_ids],
            'verified_rule_illustrations':[art for block in sorted(verified_rule_ids) for art in approval.get(block,[]) if art['url']],
            'videos':checked_clips(conn,snapshot,{key:rules[key] for key in verified_rule_ids if key in rules},footage[identity]),
            'editorial_video_candidates':private_clips.get(question['source_key'],[])+private_clips.get(str(identity),[]),
            'proposed_groups':[],
        })
    groups=assess_groups(rows,json.loads(GROUPS.read_text(encoding='utf-8')))
    return rows,groups,{'revision':revision,'bank_sources':source_documents,'lectures':list(lectures.values()),
                        'semantic_audit_available':prior_status=='available',
                        'semantic_audit_current_records':sum(item['matches_current_record'] for item in prior.values()),
                        'semantic_audit_stale_keys':[row['source_key'] for row in rows if row['semantic_audit']
                                                          and not row['semantic_audit']['matches_current_record']]}


def assess_groups(rows,definitions):
    from_key={row['source_key']:row for row in rows}
    groups=[]
    for group in definitions:
        members=[from_key[key] for key in group['questions']]
        signatures={(item['url'],item['evidence_sha256']) for item in group.get('sources',[])}
        failures=[]
        for row in members:
            proof=row['explanation_record'] or {}
            valid=(row['readiness']=='C' and row['subject']['primary']==group['domain'] and not row['subject']['needs_review']
                   and proof.get('review_status')=='verified' and proof.get('review_method')=='content_review'
                   and proof.get('question_sha256')==row['question_sha256']
                   and (proof.get('source_url'),proof.get('source_sha256')) in signatures
                   and (not proof.get('expert_required') or proof.get('expert_review_recorded'))
                   and bool((row['semantic_audit'] or {}).get('matches_current_record'))
                   and row['semantic_audit']['status']=='matches_current_rule')
            if not valid:
                failures.append(row['id'])
            row['proposed_groups'].append(group['id'])
        ready=bool(signatures) and not failures
        if ready:
            for row in members:
                row['readiness']='B'
                row['reason']='Є перевірені пояснення та незалежний від варіантів навчальний розділ джерела.'
        groups.append({**group,'status':'materials_ready' if ready else 'needs_editorial_review',
                       'review_required':not ready,'question_ids':[row['id'] for row in members],
                       'evidence_gap_ids':failures,'member_domains':sorted({row['subject']['primary'] for row in members}),
                       'verified_explanations':sum((row['explanation_record'] or {}).get('review_status')=='verified'
                                                  and row['explanation_available'] for row in members),
                       'available_explanations':sum(row['explanation_available'] for row in members),
                       'question_images':sum(bool(row['question_images']) for row in members),
                       'verified_video_links':sum(any(clip['status']=='verified' for clip in row['videos']) for row in members),
        })
    return groups


def totals(rows):
    types=Counter(row['readiness'] for row in rows)
    return {'total':len(rows),**{key:types[key] for key in 'ABCD'},
            'explanation_available':sum(row['explanation_available'] for row in rows),
            'explanation_unavailable':sum(not row['explanation_available'] for row in rows),
            'question_image':sum(bool(row['question_images']) for row in rows),
            'verified_question_illustration':sum(bool(row['verified_question_illustrations']) for row in rows),
            'verified_video':sum(any(clip['status']=='verified' for clip in row['videos']) for row in rows),
            'needs_subject_review':sum(row['subject']['needs_review'] for row in rows),
            'unavailable_question_images':sum(any(not image['available'] for image in row['question_images']) for row in rows),
            'D_with_explanation':sum(row['readiness']=='D' and row['explanation_available'] for row in rows),
            'D_without_explanation':sum(row['readiness']=='D' and not row['explanation_available'] for row in rows)}


def statistics(rows,groups,context):
    by_domain={domain:totals([row for row in rows if row['subject']['primary']==domain]) for domain in DOMAINS}
    links=defaultdict(list)
    for row in rows:
        tag=('both' if row['confirmed_count'] and row['candidate_count'] else 'confirmed_only' if row['confirmed_count']
             else 'candidate_only' if row['candidate_count'] else 'neither')
        links[tag].append(row)

    def breakdown(items):
        return {domain:{'total':sum(row['subject']['primary']==domain for row in items),
                        **{status:sum(row['subject']['primary']==domain and row['pdr_applicability']==status for row in items)
                           for status in ('has_direct_rule','direct_rule_pending','check_applicability','not_needed')}}
                for domain in DOMAINS}

    counts={tag:len(links[tag]) for tag in ('confirmed_only','both','candidate_only','neither')}
    if (sum(counts.values())!=2332 or sum(item['total'] for item in by_domain.values())!=2332
            or any(sum(row[key] for key in 'ABCD')!=row['total'] for row in by_domain.values())):
        raise ValueError('Readiness and link categories must partition the bank')
    return {'release':context,'total':totals(rows),'domains':by_domain,
            'secondary_domain_counts':dict(Counter(domain for row in rows for domain in row['subject']['secondary'])),
            'link_counts':counts,'with_confirmed_link':counts['confirmed_only']+counts['both'],
            'with_candidate_link':counts['candidate_only']+counts['both'],
            'overlap_ids':[{key:row[key] for key in ('id','source_key','confirmed_count','candidate_count')}
                           for row in links['both']],
            'accepted_links_with_readiness_hold':[{key:row[key] for key in ('id','source_key','reason')}
                for row in rows if row['confirmed_count'] and row['readiness']!='A'],
            'candidate_domains':breakdown(links['candidate_only']+links['both']),
            'neither_domains':breakdown(links['neither']),
            'groups_proposed':len(groups),'groups_materials_ready':sum(group['status']=='materials_ready' for group in groups)}


EXAMPLES = {
    'pdr':('1:5','8.2:1','37:51','56:17'),
    'medicine':('37:5','37:15','37:22','37:36'),
    'technical':('49:12','49:18','49:52','53:37','45:25'),
    'safety':('35:81','37:28','38:12'),
    'legal':('36:1','39:1','45:6'),
    'transport':('48:52','52:19','54:5','60:6'),
}
MOH='https://moz.gov.ua/uk/decrees/nakaz-moz-ukraini-vid-09032022--441-pro-zatverdzhennja-porjadkiv-nadannja-domedichnoi-dopomogi-osobam-pri-nevidkladnih-stanah'
ERC='https://www.erc.edu/science-research/guidelines/guidelines-2025/'


def report(rows,groups,stats):
    overall=stats['total']
    result=['# Предметні області та готовність навчальних матеріалів',
        '',f"Перевірено **{overall['total']} стабільних ID** поточної практичної публікації PostgreSQL. "
        f"Окремо звірено всі {sum(len(row['options']) for row in rows)} варіантів, збережені ключі, тексти й поточні редакційні докази.",
        '', 'Основна область визначається за навчальною дією або знанням, потрібним для відповіді. '
        'Для сукупного ключа враховано його складові. Тема банку й пояснення дають контекст, а нормативна прив’язка перевіряється окремо. '
        'Реєстр зберігає ознаки в запитанні, ключі, інших варіантах, поясненні та рішення для змішаних випадків.',
        '', f"З попереднього поштучного семантичного аудиту збіглося зі знімком "
        f"{stats['release']['semantic_audit_current_records']} записів. "
        f"Записи {', '.join(stats['release']['semantic_audit_stale_keys']) or 'без розбіжностей знімка'} "
        'оцінено за поточними доказами. Ця інвентаризація не є новою незалежною експертизою кожного запитання.',
        '', '| Предметна область | Усього | Готова теорія ПДР (A) | Тематичний матеріал (B) | Є лише пояснення (C) | Потрібне доопрацювання (D) |',
        '| --- | ---: | ---: | ---: | ---: | ---: |']
    for domain,caption in DOMAINS.items():
        row=stats['domains'][domain]
        result.append(f"| {caption} | {row['total']} | {row['A']} | {row['B']} | {row['C']} | {row['D']} |")
    result += [f"| **Усього** | **{overall['total']}** | **{overall['A']}** | **{overall['B']}** | **{overall['C']}** | **{overall['D']}** |",
        '', f"Додаткові області не входять удруге до підсумку. Для {overall['needs_subject_review']} записів "
        'збережено причину неоднозначності та запропоновану основну область.',
        '', f"Доступні пояснення до {overall['explanation_available']} запитань. У {overall['explanation_unavailable']} "
        'немає окремого пояснення після відповіді. Для частини з них доступна підтверджена теорія ПДР.',
        f"Серед типу D у {overall['D_with_explanation']} пояснення вже є, але бракує редакційного рішення або доказів якості. "
        f"У {overall['D_without_explanation']} доступного пояснення немає.",'',
        f"Медичних запитань із достатнім матеріалом для окремого блоку — {stats['domains']['medicine']['B']}. "
        f"Технічних із достатнім матеріалом — {stats['domains']['technical']['A']+stats['domains']['technical']['B']}, "
        f"з них {stats['domains']['technical']['A']} за прямими технічними вимогами ПДР і {stats['domains']['technical']['B']} для тематичних груп.",
        '', f"Запропоновано {stats['groups_proposed']} груп. Для {stats['groups_materials_ready']} з них є достатні матеріали, "
        'щоб на наступному етапі скласти окремий блок. Позначка B описує готовність матеріалів для підготовки.',
        '', '## Як узгоджується попередня статистика','']
    counts=stats['link_counts']
    result += [f"Зв’язки перераховано за поточними збереженими доказами. **{stats['with_confirmed_link']}** запитань мають "
        f"підтверджений зв’язок, **{stats['with_candidate_link']}** мають кандидата, **{counts['neither']}** без обох.",
        f"Неперетинний розподіл дає **{counts['confirmed_only']} + {counts['both']} + {counts['candidate_only']} + {counts['neither']} = 2 332**.",
        '', 'Перетин має такі записи','']
    for row in stats['overlap_ids']:
        result.append(f"- **{row['source_key']} (ID {row['id']})**. Підтверджених зв’язків {row['confirmed_count']}, "
                      f"кандидатних {row['candidate_count']}.")
    held=stats['accepted_links_with_readiness_hold']
    if held:
        result += ['', f"У {len(held)} запитань є підтверджені зв’язки, але до типу A їх не зараховано через незакриті зауваження "
            'до формулювання, умов ключа або ілюстрації. Їхні редакційні статуси збережено. '
            +', '.join(f"{row['source_key']} (ID {row['id']})" for row in held)+'.']
    result += ['', 'У таблиці «ПДР не потрібні» означає, що навчальна відповідь належить до іншого джерела або навички. '
        'Для спірної застосовності збережено окрему позначку check_applicability у JSON.',
        '', '| Область | Є кандидати | ПДР не потрібні серед кандидатів | Без теорії і кандидатів | ПДР не потрібні серед них |',
        '| --- | ---: | ---: | ---: | ---: |']
    for domain,title in DOMAINS.items():
        a,b=stats['candidate_domains'][domain],stats['neither_domains'][domain]
        result.append(f"| {title} | {a['total']} | {a['not_needed']} | {b['total']} | {b['not_needed']} |")
    result.append(f"| **Усього** | {stats['with_candidate_link']} | {sum(a['not_needed'] for a in stats['candidate_domains'].values())} | "
                  f"{counts['neither']} | {sum(b['not_needed'] for b in stats['neither_domains'].values())} |")
    result+=['', '## Приклади та якість джерел','']
    by_code={row['source_key']:row for row in rows}
    for domain,examples in EXAMPLES.items():
        result.extend([f"### {DOMAINS[domain]}",''])
        chosen=[by_code[code] for code in examples if by_code[code]['subject']['primary']==domain]
        if len(chosen)<3:
            chosen.extend(row for row in rows if row['subject']['primary']==domain and row not in chosen)
        for row in chosen[:4]:
            body=' '.join(row['body'].split())
            result.append(f"- {row['source_key']} · **ID {row['id']}** · **{row['readiness']}**. {body}")
        result.append('')
    med=[row for row in rows if row['subject']['primary']=='medicine']
    med_unreviewed=sum(row['explanation_available'] and not (row['explanation_record'] or {}).get('expert_review_recorded')
                       for row in med)
    result += [
        f"Для {med_unreviewed} медичних запитань є опубліковані пояснення без запису про медичну експертизу. "
        'Наприклад, пояснення до 37:5 посилається на порядок для дорослих. 37:15 потребує явно заданого дихального контексту. '
        '37:22 і 37:26 мають застереження щодо тестової відповіді. Останні випадки потребують редакції перед використанням '
        f"як навчального алгоритму. [МОЗ № 441]({MOH}) · [ERC 2025]({ERC})",
        '', 'У технічних поясненнях є університетські матеріали ХНАДУ й ВНТУ, керівництво Ford і матеріали Michelin. '
        'Достатність перевірялась у межах конкретного поняття і моделі джерела. '
        'Наприклад, 53:37 (ID 2181) має пояснення, але офіційний PDF і активний ключ розходяться. Це тип D.',
        '', 'Лекції № 11–13 наявні в каталозі. Навігаційна глава засвідчує тему й місце у відео. '
        'Підтверджені фрагменти рахуються за чинними прив’язками до запитань. '
        'У лекції «Медицина» опублікований фрагмент для 2:2 і 37:51 стосується організації допомоги після ДТП. '
        'Самостійних перевірених медичних фрагментів для клінічного алгоритму не встановлено.',
        '', '## Тематичні групи','']
    for group in groups:
        ids=', '.join(f"{key} ({identity})" for key,identity in zip(group['questions'],group['question_ids']))
        result += [f"### {group['title']}",'',
                   f"{DOMAINS[group['domain']]} · {'Матеріал достатній для підготовки' if not group['review_required'] else 'Потрібна редакційна перевірка'}",
                   '',ids,'',group['rationale'],group['material'],group['gap'],'']
        for source in group.get('sources',[]):
            result.append(f"- [{source['title']}]({source['url']})")
        if group.get('sources'):
            result.append('')
    result += ['## Структура для наступного етапу','',
        'Для тематичного матеріалу варто зберігати область, поняття, навчальну мету, межі застосування, джерело '
        'з версією та точним місцем, доказ перевірки кожного ID, роль ілюстрації, ліцензію, прив’язки відео й рішення редактора. '
        'Кандидатна група й допущений матеріал мають окремі статуси.',
        '', 'Записи A використовують підтверджений ПДР. Для майбутнього типу B годиться коротка добірка на одну мету з можливістю '
        'розділити пов’язані підпоняття. C залишається повторенням із наявним поясненням після відповіді. D зберігає '
        'доступність запитання і позначку для редакції. Реєстр має точні ID обох груп у полі readiness.',
        '', '[Повний реєстр](inventory.json) · [Таблиця CSV](inventory.csv) · [Зведені дані](summary.json) · [Навчальні групи](groups.json)']
    return '\n'.join(result)+'\n'


def export(out,rows,groups,context):
    out.mkdir(parents=True,exist_ok=True)
    stats=statistics(rows,groups,context)
    for name,value in (('inventory',rows),('groups',groups),('summary',stats)):
        (out/f'{name}.json').write_text(json.dumps(value,ensure_ascii=False,indent=2,default=str)+'\n',encoding='utf-8')
    with (out/'inventory.csv').open('w',encoding='utf-8-sig',newline='') as stream:
        fields=('id','source_key','topic_code','primary','secondary','subject_review','readiness','pdr_applicability',
                'explanation_available','confirmed_count','candidate_count','reason','classification_reason')
        writer=csv.DictWriter(stream,fieldnames=fields,extrasaction='ignore')
        writer.writeheader()
        for row in rows:
            domain=row['subject']
            writer.writerow({**row,'primary':domain['primary'],'secondary':','.join(domain['secondary']),
                             'subject_review':domain['needs_review'],'classification_reason':domain['reason']})
    (out/'report.md').write_text(report(rows,groups,stats),encoding='utf-8')
    return stats


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out',type=Path,default=OUTPUT)
    parser.add_argument('--semantic-ledger',type=Path,default=SEMANTIC)
    args=parser.parse_args()
    with ProjectPostgres().connect() as connection,connection.transaction():
        connection.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        result=audit(connection,args.semantic_ledger)
    stats=export(args.out,*result)
    print(json.dumps({'total':stats['total'],'domains':stats['domains'],'links':stats['link_counts'],
                      'groups':[stats['groups_proposed'],stats['groups_materials_ready']]},ensure_ascii=False))
