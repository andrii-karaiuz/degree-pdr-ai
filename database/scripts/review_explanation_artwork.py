"""Save the 300-question visual review; import explicit selections without granting rights.

Staging is idempotent. Neither action creates an explanation-use permission or
changes the question bank, rule reviews, normative text or existing permissions.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from backend.app.explanations import question_snapshot,text_sha
from backend.app.explanation_illustrations import proof_sha
from local_postgres import ProjectPostgres

RUN=ROOT/'database/generated/explanation-illustrations'
LEDGER=ROOT/'docs/illustrations/explanation-pilot-300.json'


def compile_review():
    questions=json.loads((RUN/'pilot-proposals.json').read_text(encoding='utf8'))
    first=json.loads((RUN/'review-progress.json').read_text(encoding='utf8'))
    last=json.loads((RUN/'review-final-additions.json').read_text(encoding='utf8'))
    selected={**first['selected'],**last['selected']};notes={**first['notes'],**last['notes']}
    # Final inspection of the actual chosen variants, rather than the first
    # source image on each contact sheet.
    for index in ('125','126'):selected.pop(index,None)
    notes['125']=notes['126']="На запитанні статична табличка, на 856 світна додаткова секція: попри однаковий обов'язок пропуску не підміняти тип сигналу."
    selected.update({'176':[601],'204':[601],'183':[609],'205':[609],'195':[635],'209':[636]})
    notes.update({'176':'601: перестроювання праворуч із наданням дороги смузі, що вже зайнята.',
        '204':'601: перестроювання праворуч, покажчик повороту й надання дороги.',
        '183':'609: поворот ліворуч поза перехрестям, крайня смуга і пропуск зустрічних.',
        '205':"609: приклад маневру поза перехрестям; обов'язковий сигнал та безпека залишаються в тексті.",
        '195':'635: заборона заднього ходу саме в тунелі; не використовувати 630 з автомагістраллю.',
        '209':'636: заборона заднього ходу в умовах обмеженої оглядовості на повороті.'})
    artwork={a['id']:a for a in json.loads((RUN/'inventory.json').read_text(encoding='utf8'))['artwork']}
    rows=[]
    for index,q in enumerate(questions,1):
        ids=selected.get(str(index),[])
        rationale=notes.get(str(index)) or (
            'Зіставлено зображення запитання, правильний варіант, конкретний нормативний блок і напрямки/умови схеми.' if ids else
            'Додаткову схему не обрано: наявне зображення запитання вже показує потрібний знак/елемент або додаткова схема не уточнює конкретної ситуації.')
        choices=[]
        for position,art_id in enumerate(ids,1):
            a=artwork[art_id]
            links=[r for r in q['rules'] if r['block_id']==a['block_id'] and art_id in r['artwork_ids']]
            if len(links)!=1:raise ValueError(('Selection outside exact verified block',index,q['id'],art_id))
            r=links[0]
            reference=r.get('number') or a.get('point_code')
            caption=(f"Приклад до {'знака' if r['section']==33 else 'розмітки' if r['section']==34 else 'пункту'} {reference}."
                if reference else 'Ілюстрація до наведеного положення ПДР.')
            if index in (218,246):caption='Приклад дозволеного руху мотоцикла без бокового причепа маршрутною смугою.'
            if index==263:caption="Контрприклад: зупинка заборонена, якщо неможливий зустрічний роз’їзд або об’їзд."
            if index==296:caption='Зупинка на самому переїзді заборонена; 50-метрове обмеження перед ним стосується стоянки.'
            choices.append({'illustration_id':art_id,'block_id':r['block_id'],'locator':r['locator'],'section':r['section'],
                'point_code':r['number'],'block_sha256':r['block_sha256'],'application_sha256':text_sha(r['application_text']),
                'illustration_sha256':a['sha256'],'caption':caption,'position':position,
                'source_url':a['source_url'],'width':a['width'],'height':a['height']})
        confirmed=(ROOT/'docs/illustrations/explanation-permission-files.json').exists()
        rows.append({'index':index,'question_id':q['id'],'source_key':q['source_key'],'category':q['category'],
            'question_sha256':q['rules'][0]['question_sha256'],'revision_id':q['revision_id'],
            'review_sha256':proof_sha(q['evidence']),'decision':('selected' if confirmed else 'selected_pending_permission') if ids else 'text_only',
            'rationale':rationale,'question_image_ids':[i['id'] for i in q['images']],'selections':choices})
    assert len(rows)==300 and len({r['question_id'] for r in rows})==300
    result={'scope':'pilot','edition_date':'2026-10-14','permission_status':'confirmed_for_test_explanations' if confirmed else 'unconfirmed_for_test_explanations',
        'review_method':'Human-readable contact sheets: question image, exact verified block/application, source artwork and saved answer; manual rejection of mismatched situations and visual repeats.',
        'questions':rows}
    LEDGER.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    print('Reviewed',len(rows),'selected questions',sum(bool(r['selections']) for r in rows),'placements',sum(len(r['selections']) for r in rows))
    print('By category',dict(Counter(r['category'] for r in rows if r['selections'])))


def stage():
    ledger=json.loads(LEDGER.read_text(encoding='utf8'))
    db=ProjectPostgres().connect()
    try:
        with db.transaction():
            for q in ledger['questions']:
                current=question_snapshot(db,q['question_id'])
                review=db.execute('SELECT * FROM question_rule_review WHERE question_id=%s AND revision_id=%s',
                    (q['question_id'],q['revision_id'])).fetchone()
                if (not review or review['status']!='verified' or current['sha256']!=q['question_sha256']
                    or proof_sha(review['evidence'])!=q['review_sha256']):raise ValueError(('Stale question review',q['source_key']))
                for s in q['selections']:
                    values=(q['question_id'],q['revision_id'],s['block_id'],s['illustration_id'],q['question_sha256'],
                        q['review_sha256'],s['block_sha256'],s['application_sha256'],s['illustration_sha256'],s['caption'],
                        q['rationale'],s['position'])
                    db.execute('''INSERT INTO explanation_illustration(question_id,revision_id,block_id,illustration_id,
                        question_sha256,review_sha256,block_sha256,application_sha256,illustration_sha256,
                        caption,rationale,position,review_status,stage,reviewed_by)
                        VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'verified','pilot','codex-visual-review-300')
                        ON CONFLICT(question_id,illustration_id) DO UPDATE SET
                        question_sha256=excluded.question_sha256,review_sha256=excluded.review_sha256,
                        block_sha256=excluded.block_sha256,application_sha256=excluded.application_sha256,
                        illustration_sha256=excluded.illustration_sha256,caption=excluded.caption,rationale=excluded.rationale,
                        position=excluded.position,review_status=excluded.review_status,reviewed_by=excluded.reviewed_by''',values)
        print('Staged explicit selections; explanation-use permissions were not created or modified.')
    finally:db.close()


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('action',choices=['compile_review','stage']);args=p.parse_args()
    globals()[args.action]()
