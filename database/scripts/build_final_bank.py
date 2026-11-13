"""Build a unified local bank and offline PostgreSQL projection. Never connects to a DB."""
from __future__ import annotations
import argparse,copy,hashlib,json,re
from collections import Counter,defaultdict
from datetime import date,datetime,timezone
from pathlib import Path
from import_official import ROOT,local_path,sha,write_json,norm
from review_tool import ReviewStore


def read(path):return json.loads(path.read_text(encoding='utf-8'))


def require(condition,message):
    if not condition:raise ValueError(message)


def content_hash(body,options):
    return hashlib.sha256(json.dumps([body,[{'ordinal':o['ordinal'],'body':o['body']} for o in options]],ensure_ascii=False,sort_keys=True).encode()).hexdigest()


def split_records(records):
    confirmed=[];pending=[];seen=set()
    for q in records:
        require(q['source_key'] not in seen,'Duplicate source key');seen.add(q['source_key'])
        ordinals=[o['ordinal'] for o in q['options']]
        require(2<=len(ordinals)<=5 and ordinals==list(range(1,len(ordinals)+1)),'Invalid numbered options')
        if q['status']=='confirmed':
            require(type(q['correct_ordinal']) is int and q['correct_ordinal'] in ordinals,'Invalid confirmed answer')
            require(sum(o['is_correct'] is True for o in q['options'])==1,'Exactly one correct answer required')
            require(all(type(o['is_correct']) is bool for o in q['options']),'Confirmed options need booleans')
            require(all(o['is_correct']==(o['ordinal']==q['correct_ordinal']) for o in q['options']),'Correct flags must match the confirmed ordinal')
            require(q['answer_source_page'] is not None and q['reviewed_at'],'Missing answer provenance')
            confirmed.append(q)
        elif q['status']=='needs_review':
            require(q['correct_ordinal'] is None and all(o['is_correct'] is None for o in q['options']),'Pending answer must remain unknown')
            pending.append(q)
        else:raise ValueError('Unknown review state')
    return confirmed,pending


def resolve_evidence(path,digest,source):
    if not path or not digest:raise ValueError('Missing evidence path/hash')
    for parent in [ROOT,source.parent,source.parent.parent,local_path('full-bank')]:
        candidate=(parent/path).resolve()
        if candidate.is_relative_to(ROOT.resolve()) and candidate.is_file() and sha(candidate)==digest:
            return str(candidate.relative_to(ROOT)).replace('\\','/')
    raise ValueError(f'Missing or changed evidence: {path}')


def projection(records,topics,release,documents):
    require(all(q['status']=='confirmed' for q in records),'Never project needs_review records into strict question tables')
    tables={'bank_release':[{'id':1,'edition':release['edition'],'source_url':release['source_url'],
             'order_date':release['order_date'],'order_number':release['order_number'],'rights_status':release['rights_status'],
             'scope':'full' if len(records)==2332 else 'sample','reviewer':release['reviewer'],'reviewed_at':release['reviewed_at']}],
            'source_document':[],'topic':[],'question':[],'answer_option':[],
            'media_asset':[],'question_media':[],'vehicle_category':[],'question_category':[]}
    for i,d in enumerate(documents,1):tables['source_document'].append({'id':i,'release_id':1,**{k:d[k] for k in ['kind','url','sha256','page_count']}})
    topic_ids={}
    for i,t in enumerate(topics,1):topic_ids[t['code']]=i;tables['topic'].append({'id':i,'release_id':1,'code':t['code'],'title':t['title']})
    assets={};categories=set()
    for i,q in enumerate(records,1):
        tables['question'].append({'id':i,'release_id':1,'topic_id':topic_ids[q['topic_code']],
            **{k:q[k] for k in ['source_key','body','source_pages','content_sha256','reviewed_at']}})
        for o in q['options']:
            tables['answer_option'].append({'question_id':i,'ordinal':o['ordinal'],'body':o['body'],'is_correct':o['is_correct'],
                'answer_source_page':q['answer_source_page'] if o['is_correct'] else None})
        illustrations=[a for a in q['images'] if a.get('role','illustration')=='illustration']
        for n,a in enumerate(illustrations,1):
            key=(a['sha256'],a['source_page'])
            if key not in assets:
                mid=len(assets)+1;assets[key]=mid
                tables['media_asset'].append({'id':mid,'release_id':1,'local_path':a['path'],'sha256':a['sha256'],
                    'source_page':a['source_page'],'rights_status':release['rights_status']})
            tables['question_media'].append({'question_id':i,'release_id':1,'media_id':assets[key],'ordinal':n})
        if q['categories_status']=='reviewed':
            for code in q['categories']:
                categories.add(code);tables['question_category'].append({'question_id':i,'category_code':code})
    tables['vehicle_category']=[{'code':c} for c in sorted(categories)]
    return {'purpose':'OFFLINE PREFLIGHT ONLY; not an import command',
            'id_policy':'IDs are projection-local. A future loader must omit GENERATED ALWAYS identities, use RETURNING id and remap all foreign keys. Do not insert these IDs into an existing database.',
            'excludes_needs_review':True,'tables':tables}


def validate_projection(data,schema):
    from pglast import ast,parse_sql
    columns={}
    statements=parse_sql(schema.read_text(encoding='utf-8'))
    for raw in statements:
        stmt=raw.stmt
        if isinstance(stmt,ast.CreateStmt):columns[stmt.relation.relname]={e.colname for e in stmt.tableElts or [] if isinstance(e,ast.ColumnDef)}
    tables=data['tables']
    for name,rows in tables.items():
        require(name in columns,f'Table absent from project schema: {name}')
        require(all(set(row)<=columns[name] for row in rows),f'Unexpected columns in {name}')
        if rows and 'id' in rows[0]:require(len({r['id'] for r in rows})==len(rows),f'Duplicate identity in {name}')
    releases={r['id'] for r in tables['bank_release']};topics={r['id']:r for r in tables['topic']}
    questions={r['id']:r for r in tables['question']};media={r['id']:r for r in tables['media_asset']}
    require(len({r['edition'] for r in tables['bank_release']})==len(releases),'Duplicate release edition')
    for r in tables['bank_release']:
        require(r['edition'] and r['source_url'] and r['order_number'] and r['reviewer'],'Missing release metadata')
        require(r['rights_status'] in {'unclear','permitted','restricted'} and r['scope'] in {'sample','full'},'Invalid release rights/scope')
        date.fromisoformat(r['order_date']);require(datetime.fromisoformat(r['reviewed_at']).tzinfo is not None,'Release review needs timezone')
    require(len({(t['release_id'],t['code']) for t in topics.values()})==len(topics),'Duplicate topic code')
    for t in topics.values():require(t['release_id'] in releases and t['code'] and t['title'].strip(),'Invalid topic identity/title')
    require(len({(q['release_id'],q['source_key']) for q in questions.values()})==len(questions),'Release question uniqueness failed')
    require(len({(a['release_id'],a['sha256'],a['source_page']) for a in media.values()})==len(media),'Media natural-key uniqueness failed')
    opts=defaultdict(list)
    for o in tables['answer_option']:
        require(o['question_id'] in questions,'Dangling answer option')
        require(type(o['ordinal']) is int and 1<=o['ordinal']<=5 and type(o['is_correct']) is bool,'Invalid option type/range')
        require(o['body'].strip(),'Empty option')
        require(not o['is_correct'] or type(o['answer_source_page']) is int and 1<=o['answer_source_page']<=11,'Correct option needs a valid key page')
        opts[o['question_id']].append(o)
    for qid,q in questions.items():
        require(q['release_id'] in releases and topics[q['topic_id']]['release_id']==q['release_id'],'Cross-release topic reference')
        require(q['body'].strip() and q['source_pages'] and all(type(p) is int and 1<=p<=539 for p in q['source_pages']),'Invalid question text/pages')
        require(len(set(q['source_pages']))==len(q['source_pages']),'Duplicate source page')
        require(re.fullmatch('[0-9a-f]{64}',q['content_sha256']) is not None,'Invalid content SHA-256')
        require(datetime.fromisoformat(q['reviewed_at']).tzinfo is not None,'Naive review timestamp')
        row=opts[qid];require(2<=len(row)<=5 and sorted(o['ordinal'] for o in row)==list(range(1,len(row)+1)),'Deferred option count/numbering constraint')
        require(sum(o['is_correct'] for o in row)==1,'Deferred exactly-one-correct constraint')
    require(len({(r['question_id'],r['ordinal']) for r in tables['question_media']})==len(tables['question_media']),'Duplicate media position')
    for r in tables['question_media']:
        require(questions[r['question_id']]['release_id']==r['release_id']==media[r['media_id']]['release_id'],'Cross-release media reference')
        require(type(r['ordinal']) is int and r['ordinal']>0,'Invalid media position')
    for a in media.values():
        require(a['release_id'] in releases and a['local_path'] and type(a['source_page']) is int and a['source_page']>0,'Invalid media source')
        require(re.fullmatch('[0-9a-f]{64}',a['sha256']) is not None and a['rights_status'] in {'unclear','permitted','restricted'},'Invalid media SHA/rights')
    require(len({(d['release_id'],d['kind']) for d in tables['source_document']})==len(tables['source_document']),'Duplicate source kind')
    for d in tables['source_document']:
        require(d['release_id'] in releases and d['kind'] in {'questions','answers','order'} and d['page_count']>0,'Invalid source document')
        require(re.fullmatch('[0-9a-f]{64}',d['sha256']) is not None,'Invalid source SHA')
    categories={c['code'] for c in tables['vehicle_category']}
    require(len(categories)==len(tables['vehicle_category']),'Duplicate vehicle category')
    require(len({(r['question_id'],r['category_code']) for r in tables['question_category']})==len(tables['question_category']),'Duplicate question category')
    for r in tables['question_category']:require(r['question_id'] in questions and r['category_code'] in categories,'Dangling category reference')
    return {'compatible_with_current_table_columns':True,'offline_constraints_passed':True,
            'schema_sha256':sha(schema),'tables':{k:len(v) for k,v in tables.items()},
            'postgresql_executed':False,'identities_must_be_remapped_on_future_import':True,
            'limitation':'SQL parsed with pglast; selected data constraints evaluated offline. No live PostgreSQL transaction or trigger execution.'}


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--out',required=True);args=parser.parse_args()
    out=local_path(args.out);require(not out.exists(),'Output already exists; choose a new path')
    research=local_path('official-reconciliation');baseline=read(research/'baseline-files.json')
    for path,digest in baseline.items():require(sha(ROOT/path)==digest,f'Previous verified data changed: {path}')
    historical=read(local_path('visual-batches/baseline.json'))
    for path,digest in historical.items():require(sha(ROOT/path)==digest,f'Original verified section changed: {path}')
    store=ReviewStore(local_path('ocr-review'),local_path('full-bank'));latest=store.latest();sources=read(ROOT/'database/sources.json')
    documents=[]
    for kind,n in [('questions',539),('answers',11)]:
        source=read(store.bank/('pages' if kind=='questions' else 'key')/'source.json');path=Path(source['path'])
        require(sha(path)==store.summary['source_hashes'][kind],'Original PDF changed')
        documents.append({'kind':kind,'url':sources[kind+'_url'],'sha256':sha(path),'page_count':n,'path':str(path.relative_to(ROOT)).replace('\\','/')})
    prior_queue={r['source_key']:r for r in read(local_path('visual-batches/final/remaining-review.json'))}
    vector={r['source_key']:r for r in read(local_path('visual-batches/final/vector-review.json'))}
    records=[];topics=[];resource_paths={};evidence_files={};original_approved={};repeat_groups=defaultdict(list)
    event_files={read(p)['id']:p for p in store.events.glob('*.json')}
    for section in store.summary['sections']:
        source=ROOT/section['json'];data=read(source);sid=section['section_id']
        topics.append({'code':sid,'title':section['title']})
        require([q['question_number'] for q in data['questions']]==list(range(1,len(data['questions'])+1)),f'Numbering gap: {sid}')
        for original in data['questions']:
            key=original['source_key'];q=copy.deepcopy(original)
            if key in store.records and store.records[key].get('source_option_repair'):
                q['options']=copy.deepcopy(store.records[key]['options']);q['source_option_repair']=store.records[key]['source_option_repair']
            current=latest.get(key);old=original.get('correct_ordinal')
            if old is not None:
                original_approved[key]=old;require(current is None or current['correct_ordinal']==old,'Previously confirmed answer changed')
            answer=current['correct_ordinal'] if current else old
            confirmed=answer is not None
            evidence=None;reviewed=None;answer_page=None
            if current:
                require(current['source_hashes']==store.summary['source_hashes'],'Wrong review PDF edition')
                require(sha(ROOT/current['question_json'])==current['question_json_sha256'],'Review question source changed')
                path=resolve_evidence(current['scan_path'],current['scan_sha256'],source)
                answer_page=current['evidence']['source_page'];reviewed=current['created_at']
                event_path=event_files[current['id']]
                evidence={'method':current['method'],'reviewer':current['reviewer'],'review_event':str(event_path.relative_to(ROOT)).replace('\\','/'),
                    'review_event_sha256':sha(event_path),'scan_path':path,'scan_sha256':current['scan_sha256'],'details':current['evidence']}
                for extra in list(current['evidence'].get('source_slices',{}).values())+current.get('additional_visual_evidence',[])+current.get('supporting_evidence',[]):
                    p=extra.get('scan_path',extra.get('path'));digest=extra.get('scan_sha256',extra.get('sha256'))
                    resolved=resolve_evidence(p,digest,source);evidence_files[resolved]=digest
            elif confirmed:
                ev=q['answer_evidence'];visual=ev.get('visual_review',ev)
                answer_page=ev.get('key_page',ev.get('source_page'));reviewed=visual['reviewed_at']
                scan=ev.get('key_page_image',ev.get('scan_path'));digest=ev.get('key_page_sha256',ev.get('scan_sha256'))
                path=resolve_evidence(scan,digest,source)
                evidence={'method':'previous_visual_scan_review','reviewer':visual['reviewer'],'scan_path':path,'scan_sha256':digest,'details':ev}
            if evidence:evidence_files[evidence['scan_path']]=evidence['scan_sha256']
            if q.get('source_option_repair'):
                repair=q['source_option_repair'];require(sha(ROOT/repair['path'])==repair['sha256'],'Option repair changed');evidence_files[repair['path']]=repair['sha256']
                for label in read(ROOT/repair['path'])['label_evidence']:evidence_files[label['image_path']]=label['image_sha256']
            options=[{'ordinal':o['ordinal'],'body':o['body'],'is_correct':o['ordinal']==answer if confirmed else None} for o in q['options']]
            images=[]
            label_objects=set()
            if q.get('source_option_repair'):
                label_objects={(r['source_page'],r['source_image_index']) for r in read(ROOT/q['source_option_repair']['path'])['label_evidence']}
            for a in q['images']:
                path=(source.parent/a['path']).resolve();require(path.is_relative_to(ROOT.resolve()) and sha(path)==a['sha256'],'Missing or changed image')
                require(a['source_page'] in q['source_pages'],'Image attached to wrong source page')
                role='source_option_label' if (a['source_page'],a.get('source_image_index')) in label_objects else 'illustration'
                asset={**a,'path':str(path.relative_to(ROOT)).replace('\\','/'),'role':role};images.append(asset);resource_paths[asset['path']]=a['sha256']
            record={'source_key':key,'topic_code':sid,'question_number':q['question_number'],'body':q['body'],
                'options':options,'correct_ordinal':answer,'status':'confirmed' if confirmed else 'needs_review',
                'source_pages':q['source_pages'],'answer_source_page':answer_page,'reviewed_at':reviewed,
                'content_sha256':content_hash(q['body'],options),'answer_evidence':evidence,
                'source_json':str(source.relative_to(ROOT)).replace('\\','/'),'source_json_sha256':sha(source),
                'images':images,'image_hashes_verified':True,'categories':q.get('categories',[]),
                'categories_status':q.get('categories_status','not_reviewed'),
                'question_text_review_status':'reviewed' if q.get('reviewed') is True else 'extracted_not_independently_proofread',
                'images_visual_review_status':'reviewed' if q.get('images_status')=='reviewed' or key in vector else 'not_independently_reviewed',
                'review_reasons':[] if confirmed else [prior_queue[key]['reason']],
                'source_option_repair':q.get('source_option_repair'),'source_renders':vector.get(key,{}).get('complete_page_render_fallbacks',[])}
            for render in record['source_renders']:require(sha(ROOT/render['path'])==render['sha256'],'Source render changed');evidence_files[render['path']]=render['sha256']
            records.append(record)
            repeat_groups[(norm(q['body']),tuple(norm(o['body']) for o in q['options']),tuple(a['sha256'] for a in images))].append(key)
    require(len(records)==2332 and len(original_approved)==211,'Unexpected bank coverage')
    confirmed,pending=split_records(records)
    require(len(confirmed)==2330 and {q['source_key'] for q in pending}=={'53:39','54:24'},'Unexpected final partition')
    require(sum(len(q['images']) for q in records)==1173,'Image count changed')
    duplicates=[v for v in repeat_groups.values() if len(v)>1]
    by_key={q['source_key']:q for q in records}
    conflicts=[g for g in duplicates if len({by_key[k]['correct_ordinal'] for k in g if by_key[k]['status']=='confirmed'})>1]
    require(not conflicts,'Conflicting answers among exact source duplicates; investigate without overwriting')
    now=datetime.now(timezone.utc).isoformat()
    release={'edition':sources['edition'],'source_url':sources['landing_url'],'order_date':sources['order_date'],'order_number':sources['order_number'],
             'rights_status':sources['rights_status'],'reviewer':'Codex: preserved prior reviews, native PDF evidence and official source comparison','reviewed_at':now}
    main_bank={'format':'degree-pdr-bank/1','asset_path_base':'project_root','release':release,'source_documents':documents,
               'topics':topics,'expected_question_count':2332,'counts':{'confirmed':len(confirmed),'needs_review':len(pending)},
               'full_import_ready':False,'records':records}
    sql=projection(confirmed,topics,release,documents);compat=validate_projection(sql,ROOT/'database/migrations/001_initial.sql')
    policy_ready=[q for q in confirmed if q['categories_status']=='reviewed' and q['question_text_review_status']=='reviewed' and q['images_visual_review_status']=='reviewed']
    report={'counts':main_bank['counts'],'total_questions':len(records),'topics':len(topics),'question_images':1173,
            'source_option_label_rasters':sum(a['role']=='source_option_label' for q in records for a in q['images']),
            'illustration_links':sum(a['role']=='illustration' for q in records for a in q['images']),
            'previous_answers_preserved':2326,'additional_confirmed':4,'prior_file_hashes_unchanged':len(baseline),
            'duplicate_keys':0,'numbering_gaps':0,'missing_images':0,'invalid_confirmed_option_sets':0,
            'source_content_repeat_groups':duplicates,'source_repeat_answer_conflicts':conflicts,
            'schema_compatibility':compat,'sql_structurally_compatible_confirmed_questions':len(confirmed),
            'legacy_importer_review_flags_complete':len(policy_ready),
            'direct_legacy_importer_input':False,'full_import_ready':False,
            'blockers':['53:39 and 54:24 remain needs_review.',
                        'Final canonical format needs an explicit loader adapter; import_official.py expects the older inventory/reviewed_bundle format.',
                        'Legacy importer requires explicit category, text and image review flags. These are preserved, never invented; most extracted records lack these flags.',
                        'Projection IDs must be remapped with database-generated identities before any future load.'],
            'rights_note':'Rights status remains unclear. This is not a PostgreSQL schema violation; publication/reuse approval remains a separate question.',
            'validation_scope':'Offline projection and evidence integrity only; no PostgreSQL service, SQL transaction, commit or push.'}
    out.mkdir(parents=True,exist_ok=False)
    write_json(out/'bank.json',main_bank);write_json(out/'confirmed.json',{'format':main_bank['format'],'release':release,'records':confirmed})
    write_json(out/'needs-review.json',{'format':main_bank['format'],'release':release,'records':pending})
    write_json(out/'postgresql-projection.json',sql);write_json(out/'validation.json',report)
    write_json(out/'resource-manifest.json',{'asset_path_base':'project_root','images':resource_paths,'evidence':evidence_files,'source_documents':documents})
    manifest={p.name:sha(p) for p in out.glob('*.json')};write_json(out/'checksums.json',manifest)
    rows=['# Итоговый набор ПДД Украины','',f'Всего: 2332. Подтверждены ответы: {len(confirmed)}. needs_review: {len(pending)}. Добавлено подтверждений: 4; прежние 2326 ответов не изменялись.',
          '','## Разрешённые случаи','',
          '- 45:16 → 1. Номера 1), 2), 3) прочитаны в исходных RGB XObject PDF (страница 446) и сопоставлены с координатами вариантов. Нумерация восстановлена отдельным слоем, исходный JSON/PDF не перезаписан.',
          '- 55:18 → 3, 62:4 → 3, 62:16 → 1. Цифры прочитаны в нативном растровом слое оригинального ключа; тексты и пронумерованные варианты совпали с официальными выдержками редакции 2024 года, значения дополнительно согласуются с опубликованными таблицами.',
          '- 53:39 и 54:24 остаются needs_review. Цифры не восстановлены по смыслу или по повторяющимся вопросам.',
          '','## Официальные альтернативы','',
          'Каталог: ../alternative-sources.json. Сравнение пяти вопросов: ../question-comparisons.json. Найдены официальные вопросы 2024, июня/сентября 2025, ключи 2024 и сентября 2025, приказ №225 с приложениями. Прямые загрузки приказа и регионального ключа вернули HTTP 403, в том числе в Edge; большие PDF превышают лимит веб-инструмента. Файлы не объявлены скачанными, их SHA-256 не выдуманы.',
          '','Автоматические веб-таблицы местами противоречивы и с пропусками; они не считаются самостоятельным подтверждением. Новые подтверждения основаны на просмотре исходных пикселей/объектов и совпадении текстов с официальной публикацией. Полную идентичность старых редакций всему текущему банку не заявляем.',
          '','## Целостность','',
          '2332 уникальных идентификатора, нумерация каждого из 65 подразделов без пропусков. Все 1173 растровых ресурса и доказательства проверены по SHA-256. Три объекта нумерации 45:16 отмечены source_option_label и сохранены для аудита; они не выдаются за иллюстрации в question_media. Осталось 1170 связей иллюстраций. У подтверждённых записей 2–5 последовательных вариантов и ровно один правильный. Повторы официального текста сохранены под собственными номерами. Исходники и ранее подтверждённые материалы неизменны.',
          '','## PostgreSQL','',
          f'Структурно {len(confirmed)} подтверждённых записей проецируются в действующую схему 001_initial.sql: проверены столбцы через pglast, внешние ключи и ограничения вариантов. Неподтверждённые записи исключены из проекции: действующий отложенный триггер требует ровно один правильный вариант.',
          '',f'Полный импорт пока не готов: остаются два needs_review; итоговый формат требует адаптера к текущему import_official.py. Полный набор старых флагов проверки текста/категорий/изображений есть только у {len(policy_ready)} записей. Отсутствующие категории не помечены как проверенные. Сама SQL-схема позволяет незаполненные необязательные связи категорий, но текущий импортёр требует явного результата их проверки.',
          '','postgresql-projection.json — только локальная проверочная модель. Её идентификаторы условные: будущий загрузчик должен получать GENERATED ALWAYS id через RETURNING и переназначать связи. Соединение с PostgreSQL и выполнение SQL не производились.',
          '','## Файлы','',
          '- bank.json — единый набор 2332 записей со статусами.',
          '- confirmed.json — 2330 подтверждённых.',
          '- needs-review.json — 2 неподтверждённых, правильные ответы null.',
          '- validation.json — целостность, совместимость и блокирующие условия.',
          '- resource-manifest.json и checksums.json — пути и контрольные суммы; пути ресурсов относительно корня проекта.',
          '','Материалы локальные и исключены из Git. Commit, push и импорт не выполнялись.','']
    (out/'REPORT.md').write_text('\n'.join(rows),encoding='utf-8')
    print(json.dumps({k:report[k] for k in ['counts','total_questions','previous_answers_preserved','additional_confirmed','sql_structurally_compatible_confirmed_questions','legacy_importer_review_flags_complete','full_import_ready']},ensure_ascii=False,indent=2))


if __name__=='__main__':main()
