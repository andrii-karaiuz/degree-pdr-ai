"""Inventory presentation text and flag potential defects without editing the bank."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]
CONTENT = ROOT/'database/content/current'
OUT = ROOT/'database/generated/test-flow/bank-text-audit.json'
WORD = re.compile(r"[а-яіїєґ]+(?:[’'ʼ][а-яіїєґ]+)*", re.I)
TOKEN = re.compile(r"[а-яіїєґa-z]+", re.I)
CHECKS = {
    'replacement_character': re.compile(r'[\ufffd\ufffe\uffff\u200b\u00ad]|[\x00-\x08\x0b\x0c\x0e-\x1f]'),
    'html_markup_or_entity': re.compile(r'</?[a-z][\w:-]*(?:\s+[^<>]*)?/?>|&(?:#(?:\d+|x[\da-f]+)|nbsp|quot|amp|lt|gt|apos)(?:;|\b)',re.I),
    'extra_horizontal_space': re.compile(r'[ \t]{2,}|[ \t]+(?=\n)'),
    'space_before_punctuation': re.compile(r'[ \t]+[,;:!?]|[ \t]+\.(?!\.)'),
    'embedded_line_break': re.compile(r'[А-ЯІЇЄҐа-яіїєґ]-?\r?\n[а-яіїєґ]'),
    'unit_without_space': re.compile(r'(?<=\d)(?:км/год|км|см|мм|кг|год|м|с|л|т)(?![\w])',re.I),
    'nonstandard_apostrophe': re.compile(r"(?<=[а-яіїєґ])[`´‘](?=[а-яіїєґ])",re.I),
    'unbalanced_guillemets': None,
}


def load(name):
    return json.loads((CONTENT/(name+'.json')).read_text(encoding='utf8'))


def inventory():
    questions={row['id']:row for row in load('question')}
    options=load('answer_option')
    staging={row['source_key']:row['payload'] for row in load('bank_record_review')
             if row['payload'].get('status')=='confirmed_external'}
    for record in load('external_practice_admission'):
        raw=staging[record['source_key']]
        questions[record['id']]={**record,'body':raw['body'],'source_pages':raw['source_pages']}
        options.extend({'question_id':record['id'],'ordinal':row['ordinal'],'body':row['body'],
                        'is_correct':row['ordinal']==record['correct_ordinal']} for row in raw['options'])
    assert len(questions)==2332
    other=[]
    blocks={row['id']:row for row in load('regulation_block')}
    links=load('regulation_question')
    by_block={}
    for row in links:
        by_block.setdefault(row['block_id'],set()).add(row['question_id'])
        if row.get('application_text'):
            other.append(('rule_application',[row['question_id']],str(row['block_id']),row['application_text']))
    for block_id,ids in by_block.items():
        other.append(('rule_text',sorted(ids),str(block_id),blocks[block_id]['body']))
    for row in load('question_explanation'):
        for field in ('explanation_text','source_title','source_section'):
            if row.get(field):other.append((field,[row['question_id']],None,row[field]))
        note=row['evidence'].get('author_note') or {}
        for field in ('text','source_title'):
            if note.get(field):other.append(('school_note_'+field,[row['question_id']],None,note[field]))
    for row in load('question_rule_review'):
        note=row['evidence'].get('author_note') or {}
        for field in ('text','source_title'):
            if note.get(field):other.append(('school_note_'+field,[row['question_id']],None,note[field]))
    for row in load('explanation_illustration'):
        if row.get('caption'):other.append(('explanation_caption',[row['question_id']],str(row['id']),row['caption']))
    for row in load('regulation_illustration'):
        if row['block_id'] in by_block:
            other.append(('illustration_title',sorted(by_block[row['block_id']]),str(row['id']),row['title']))
    for row in load('video_segment'):
        if row.get('title'):other.append(('video_segment_title',[],str(row['id']),row['title']))
    for row in load('video_lecture'):
        if row.get('title'):other.append(('video_lecture_title',[],str(row['id']),row['title']))
    for row in load('topic'):
        ids=[q['id'] for q in questions.values() if q['topic_id']==row['id']]
        other.append(('topic_title',ids,str(row['id']),row['title']))
    return questions,options,other


def normalize_word(value):
    return value.casefold().replace('’',"'").replace('ʼ',"'")


def findings(value,lexicon,split_words=False):
    for name,expression in CHECKS.items():
        if expression is not None and (hit:=expression.search(value)):yield name,hit.group()
    if value.count('«')!=value.count('»'):yield 'unbalanced_guillemets',''
    if not value.strip():yield 'empty_text',''
    for match in TOKEN.finditer(value):
        token=match.group()
        if re.search('[a-z]',token,re.I) and WORD.search(token):yield 'mixed_scripts',token
    if split_words:
        for match in WORD.finditer(value):
            token=normalize_word(match.group())
            if len(token)<7 or lexicon[token]>=4:continue
            splits=[(token[:i],token[i:]) for i in range(2,len(token)-2)
                    if lexicon[token[:i]]>=8 and lexicon[token[i:]]>=8]
            if splits:
                ranked=sorted(splits,key=lambda pair:(min(lexicon[p] for p in pair),min(map(len,pair))),reverse=True)
                yield 'possible_join',match.group()+' → '+' / '.join(' '.join(pair) for pair in ranked[:3])
            elif len(token)>=19 and lexicon[token]==1:
                yield 'unusually_long_word',match.group()


def corrected(questions,options,official_sha):
    import hashlib
    path=ROOT/'database/content/bank-text-corrections.json'
    if not path.exists():return {}
    manifest=json.loads(path.read_text(encoding='utf8'))
    assert manifest['pdf_sha256']==official_sha
    pdf=ROOT/'database/raw/POLOTNO-NAKAZ_04_09_2025.pdf'
    with pdf.open('rb') as stream:
        assert hashlib.file_digest(stream,'sha256').hexdigest()==official_sha
    import pdfplumber
    lookup={(q['id'],0):q['body'] for q in questions.values()}
    lookup.update({(row['question_id'],row['ordinal']):row['body'] for row in options})
    approved={}
    with pdfplumber.open(pdf) as source:
        pages={}
        for item in manifest['repairs']:
            identity=(item['id'],item['ordinal'])
            assert identity not in approved and lookup[identity]==item['before']
            assert questions[item['id']]['source_key']==item['source_key']
            page=item['page']
            if page not in pages:
                pages[page]=source.pages[page-1].extract_text() or ''
            source_text=' '.join(pages[page].split())
            assert all(fragment in source_text and fragment in item['before'] and fragment not in item['after']
                       for fragment in item['evidence_fragments']),item
            assert re.sub(r'\s+','',item['before'])==re.sub(r'\s+','',item['after']),item
            approved[identity]=item
    return approved


def inspect_publication(questions,options,other,repairs):
    from local_postgres import ProjectPostgres
    with ProjectPostgres().connect() as conn,conn.transaction():
        conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        by_id={row['id']:row for row in conn.execute('''SELECT id,source_key,
            bank_display_text(release_id,source_key,0,body) AS body FROM practice_question''')}
        by_option={(row['question_id'],row['ordinal']):row for row in conn.execute('''SELECT o.question_id,o.ordinal,o.is_correct,
            bank_display_text(q.release_id,q.source_key,o.ordinal,o.body) AS body
            FROM practice_answer_option o JOIN practice_question q ON q.id=o.question_id''')}
        assert set(by_id)==set(questions)
        assert len(by_option)==len(options)
        for identity,q in questions.items():
            live=by_id[identity]
            expected=repairs.get((identity,0),{}).get('after',q['body'])
            assert live['source_key']==q['source_key'] and live['body']==expected,identity
        for item in options:
            key=(item['question_id'],item['ordinal'])
            live=by_option[key]
            expected=repairs.get(key,{}).get('after',item['body'])
            assert live['body']==expected and live['is_correct']==item['is_correct'],key
        captured={(field,ids[0],value) for field,ids,_,value in other if field.startswith('school_note_')}
        notes=conn.execute('''SELECT question_id,evidence->'author_note' AS note FROM question_explanation
            WHERE evidence ? 'author_note'
            UNION ALL SELECT question_id,evidence->'author_note' FROM question_rule_review WHERE evidence ? 'author_note' ''')
        for row in notes:
            for field in ('text','source_title'):
                if value:=(row['note'] or {}).get(field):
                    entry=('school_note_'+field,row['question_id'],value)
                    if entry not in captured:
                        other.append((entry[0],[entry[1]],None,value))
                        captured.add(entry)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,default=OUT)
    parser.add_argument('--verify-publication',action='store_true',help='Compare the loopback PostgreSQL publication to canonical IDs, keys and verified repairs')
    args=parser.parse_args()
    questions,options,other=inventory()
    option_groups={}
    for option in options:option_groups.setdefault(option['question_id'],[]).append(option)
    assert set(option_groups)==set(questions)
    for group in option_groups.values():
        assert 2<=len(group)<=5 and sorted(row['ordinal'] for row in group)==list(range(1,len(group)+1))
        assert sum(row['is_correct'] for row in group)==1 and all(row['body'].strip() for row in group)
    source=next(row for row in load('source_document') if row['kind']=='questions')
    ready=corrected(questions,options,source['sha256'])
    if args.verify_publication:inspect_publication(questions,options,other,ready)
    corpus=[row['body'] for row in questions.values()]+[row['body'] for row in options]+[text for _,_,_,text in other]
    lexicon=Counter(normalize_word(word) for value in corpus for word in WORD.findall(value))
    fields=[('question',[row['id']],0,row['body']) for row in questions.values()]
    fields += [('option',[row['question_id']],row['ordinal'],row['body']) for row in options]
    fields += other
    issue_groups=[]
    for kind,ids,part,before in fields:
        repair=ready.get((ids[0],part)) if ids and kind in ('question','option') else None
        value=repair['after'] if repair else before
        hits=list(findings(value,lexicon,True))
        if hits:
            issue_groups.append({'field':kind,'id':ids,'question_numbers':[questions[q]['source_key'] for q in ids],
                                 'part':part,'findings':hits,'text':value})
    report={'question_count':len(questions),'option_count':len(options),'other_text_fields':len(other),
            'publication_verified':args.verify_publication,
            'counts_by_field':dict(Counter(field[0] for field in fields)),
            'approved_fields':[dict(value) for value in ready.values()],
            'candidate_fields':len(issue_groups),'candidate_flags':dict(Counter(name for row in issue_groups for name,_ in row['findings'])),
            'candidates':issue_groups}
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    print(json.dumps({key:value for key,value in report.items() if key not in ('candidates','approved_fields')},ensure_ascii=False))


if __name__=='__main__':main()
