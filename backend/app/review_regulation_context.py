"""Presentation of source paragraphs behind an already assigned rule."""
from collections import defaultdict
import re

from .review_mapping import rule_artwork


# Labels are editorial metadata. Source bodies are returned unchanged.
EDITORIAL_TITLES = {
    (2,'2.1'):'Документи водія',
    (2,'2.2'):'Передача керування транспортним засобом',
    (2,'2.3'):'Обов’язки водія',
    (2,'2.4'):'Дії водія на вимогу поліцейського',
    (2,'2.4-1'):'Габаритно-ваговий контроль',
    (2,'2.5'):'Огляд на стан сп’яніння',
    (2,'2.6'):'Позачерговий медичний огляд',
    (2,'2.7'):'Надання транспортного засобу в невідкладних випадках',
    (2,'2.8'):'Винятки для водіїв з інвалідністю',
    (2,'2.9'):'Заборони для водія',
    (2,'2.10'):'Дії водія у разі ДТП',
    (2,'2.11'):'Оформлення ДТП без потерпілих',
    (2,'2.12'):'Права власника транспортного засобу',
    (2,'2.13'):'Категорії транспортних засобів і право керування',
    (2,'2.14'):'Права водія',
    (15,'15.12'):'Запобігання самовільному руху транспортного засобу',
    (31,'31.4'):'Несправності, за яких експлуатацію заборонено',
}
SHARED_SIGN_TEXT={'n1973':('n1975',),'n1974':('n1975',),'n1979':('n1981',),'n1980':('n1981',)}
CURATED_SOURCE_SHA='e0548c34fc7f2965b91aaad0bead3a2271c7d6035b1d625a90b638a843518bc0'
# Boundaries checked in the official source order. Appendix lists often lack
# the numbering syntax used for section clauses. Editorial entries in a span
# are notes about revisions and remain separate in the full reader.
SOURCE_LISTS={
    'n209':('n210','n219','Категорії транспортних засобів'),
    'n343':('n344','n354','Види дорожнього обладнання'),
    'n2450':('n2451','n2451','Зовнішні габарити транспортних засобів'),
    'n2452':('n2510','n2511','Фактична маса транспортних засобів'),
    'n2455':('n2456','n2456','Навантаження на вісь'),
    'n858':('n859','n859','Граничний люфт рульового керування'),
    'n2093':('n2094','n2098','Винятки з дії заборонних знаків'),
    'n2108':('n2109','n2112','Зменшення зони дії знаків'),
    'n2263':('n2264','n2267','Позначення номерів доріг на знаках'),
    'n2320':('n2321','n2324','Таблички зони дії знаків'),
}
INSERTED = re.compile(r'^\d+(?:\.\d+)+\s*[-–]\s*(\d+)(?=\s*\.)')
LETTER = re.compile(r'^[а-яіїєґ]\)$')
SIGN = re.compile(r'^[\d.,\s\-–]+[“«"]\s*([^”»"]+)[”»"]')
MARKING = re.compile(r'^[\d.]+\s*\(([^()]+)\)\s*[-–—]')


def point(row):
    number=row['number']
    if row['section_number']<33 and row['kind']=='clause' and (suffix:=INSERTED.match(row['body'])):
        return f'{number}-{suffix[1]}'
    return number


def outline(rows, *, source_lists=False):
    """Track source order within the section and the numbered appendices separately."""
    parents={}
    clauses=[]
    item=None
    markings_intro=None
    current=None
    for row in rows:
        section,group=row['section_number'],row['group_code']
        if (section,group)!=current or row['kind']=='group':
            clauses=[];item=None;markings_intro=None;current=section,group
        if row['kind']=='editorial':
            continue
        if row['kind']=='clause':
            item=None
            code=point(row)
            while clauses and (section>=33 or not code.startswith(point(clauses[-1])+'.')):
                clauses.pop()
            if clauses:
                parents[row['id']]=clauses[-1]['id']
            elif markings_intro:
                parents[row['id']]=markings_intro
            clauses.append(row)
        elif section<33 and clauses and row['kind'] in ('paragraph','table'):
            label=row['number'] or ''
            if LETTER.fullmatch(label):
                parents[row['id']]=clauses[-1]['id']
                item=row if row['body'].rstrip().endswith(':') else None
            elif row['kind']=='table':
                parents[row['id']]=clauses[-1]['id']
            elif section==1 and point(clauses[-1])=='1.10' and not row['body'].lstrip().startswith(('- ','– ','— ')):
                parents[row['id']]=clauses[-1]['id']
                item=row if row['body'].rstrip().endswith(':') else None
            else:
                parents[row['id']]=(item or clauses[-1])['id']
        elif section>=33 and clauses and clauses[-1]['body'].rstrip().endswith(':') and row['kind'] in ('paragraph','table'):
            parents[row['id']]=clauses[-1]['id']
        elif section==34 and not clauses and row['kind']=='paragraph' and row['body'].rstrip().endswith(':'):
            markings_intro=row['id']
    if source_lists:
        index={row['locator']:i for i,row in enumerate(rows)}
        for anchor,(first,last,_) in SOURCE_LISTS.items():
            if any(locator not in index for locator in (anchor,first,last)):
                continue
            parent=rows[index[anchor]]
            if not parent['body'].rstrip().endswith(':'):
                continue
            for child in rows[index[first]:index[last]+1]:
                if (child['section_number'],child['group_code'])==(parent['section_number'],parent['group_code']) and child['kind'] not in ('editorial','group'):
                    parents[child['id']]=parent['id']
    return parents


def contexts(rows, selected, *, question_rules=None, verified=(), source_lists=False):
    by_id={row['id']:row for row in rows}
    by_locator={row['locator']:row['id'] for row in rows}
    parents=outline(rows,source_lists=source_lists)
    children=defaultdict(list)
    for child,parent in parents.items():
        children[parent].append(child)
    links=defaultdict(set)
    for link in verified:
        links[link['question_id']].add(link['block_id'])
    questions=defaultdict(list)
    for question,ref in (question_rules or {}).items():
        questions[ref['block_id']].append(int(question))

    def descendants(identity):
        for child in children[identity]:
            yield child
            yield from descendants(child)

    headings={}
    used=set()
    for identity in selected:
        rule=by_id[identity]
        chain=[]
        parent=parents.get(identity)
        while parent is not None:
            chain.append(by_id[parent]);parent=parents.get(parent)
        branch=set(descendants(identity))
        if branch and rule['body'].rstrip().endswith(':') and questions[identity]:
            matches=[links[question]&branch for question in questions[identity]]
            if all(matches):
                relevant=set().union(*matches)
                branch=set(relevant)
                for child in relevant:
                    branch.update(descendants(child))
                    parent=parents[child]
                    while parent!=identity:
                        branch.add(parent);parent=parents[parent]
        used.update([identity,*(ancestor['id'] for ancestor in chain),*branch])
        used.update(by_locator[locator] for locator in SHARED_SIGN_TEXT.get(rule['locator'],()) if locator in by_locator)
        section=rule['section_number']
        clause=rule if rule['kind']=='clause' else next((row for row in chain if row['kind']=='clause'),None)
        if source_lists and clause and section==33 and not SIGN.match(clause['body']):
            clause=None
        code=point(clause) if clause else None
        if code and rule['kind']=='paragraph' and LETTER.fullmatch(rule['number'] or ''):
            number=f'{code} «{rule["number"][:-1]}»'
        else:
            number=code
        term=SIGN.match(rule['body']) if section==33 and rule['kind']=='clause' else (
            MARKING.match(rule['body']) if source_lists and section==34 and rule['kind']=='clause' else None)
        definition=rule['body'].partition(' - ') if code=='1.10' and rule['kind']=='paragraph' else None
        editorial=(SOURCE_LISTS[rule['locator']][2] if source_lists and rule['locator'] in SOURCE_LISTS else
                   EDITORIAL_TITLES.get((section,code)))
        # An independently reviewed title is carried by the original reference.
        title=editorial or (term[1].strip() if term else None) or (
            definition[0].strip() if definition and definition[1] and not rule['body'].startswith('- ') else None)
        headings[identity]={'title':title,'number':number,'is_sign':section==33,'is_marking':section==34}
    return [row for row in rows if row['id'] in used],headings


def web_regulation_context(conn, block, revision, *, source_lists=False):
    selected=[row['id'] for row in (block.get('material') or {}).get('rules',())]
    return resolve_regulation_context(conn,selected,revision,question_rules=block.get('question_rules',{}),source_lists=source_lists)


def resolve_regulation_context(conn, selected, revision, *, question_rules=None, source_lists=True):
    if not selected or not revision:
        return None
    if source_lists:
        source=conn.execute('SELECT source_sha256 FROM regulation_revision WHERE id=%s',(revision,)).fetchone()
        source_lists=bool(source and source['source_sha256']==CURATED_SOURCE_SHA)
    rows=conn.execute('''SELECT b.*,s.number AS section_number FROM regulation_block b
        JOIN regulation_section s ON s.id=b.section_id
        WHERE b.revision_id=%s AND b.section_id IN (
            SELECT section_id FROM regulation_block WHERE revision_id=%s AND id=ANY(%s))
        ORDER BY s.number,b.position''',(revision,revision,selected)).fetchall()
    ids={row['id'] for row in rows}
    if not set(selected)<=ids:
        return None
    needed={row['id'] for row in rows if row['id'] in selected and row['body'].rstrip().endswith(':')}
    questions=[int(question) for question,ref in (question_rules or {}).items() if ref['block_id'] in needed]
    from .review_evidence import verified_links
    evidence=verified_links(conn,questions=questions) if questions else ()
    rules,labels=contexts(rows,selected,question_rules=question_rules,verified=evidence,source_lists=source_lists)
    artwork=rule_artwork(conn,[row['id'] for row in rules],for_learning=True)
    return {'rules':[{**row,'illustrations':[art for art in artwork.get(row['id'],()) if art['url']]} for row in rules],
            'labels':labels}
