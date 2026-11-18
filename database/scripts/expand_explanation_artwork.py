"""Apply the completed exact-block visual review outside the 300-question pilot.

Selection IDs are manual decisions, never inferred from keywords or a section.
Existing question diagrams are retained instead of adding another road scene.
"""
import json,re,sys
from pathlib import Path
from collections import Counter

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from backend.app.explanations import question_snapshot,text_sha
from backend.app.explanation_illustrations import proof_sha
from local_postgres import ProjectPostgres

RUN=ROOT/'database/generated/explanation-illustrations'
LEDGER=ROOT/'docs/illustrations/explanation-expanded-review.json'

CAPTIONS={
 10:'Довільно накатані колії не є автомобільною дорогою.',
 144:'Дві проїзні частини, відокремлені розділювальною смугою.',
 263:'D1: не більше 16 пасажирських місць; разом із місцем водія — не більше 17.',
 386:'Двері під час руху відчиняти заборонено; дочекайтеся повної зупинки.',
 433:'Умовна форма попереджувальних знаків.',443:'Умовна форма заборонних знаків.',
 446:'Умовна форма наказових знаків.',449:'Одна з форм інформаційно-вказівних знаків.',
 507:'При вимкнених реверсивних світлофорах в’їжджати на відповідну смугу заборонено.',
 563:'Відстань подавання сигналу в населеному пункті: 50–100 м до маневру.',
 564:'Відстань подавання сигналу поза населеним пунктом: 150–200 м до маневру.',
 570:'Приклад подавання звукового сигналу під час обгону поза населеним пунктом.',
 655:'Крайня ліва смуга для вантажних ТЗ понад 3,5 т: рух прямо заборонено, поворот ліворуч і розворот дозволені.',
 656:'Приклад обмеження крайньої лівої смуги на дорогах із трьома й більше смугами в одному напрямку.',
 749:'Небезпечне повернення після обгону: потрібно завчасно переконатися у можливості безпечного маневру.',
 973:'Дітей зростом менше 150 см на задньому сидінні мотоцикла або мопеда перевозити заборонено.',
 1020:'Заборонений випадок: маса ТЗ із несправними гальмами перевищує половину маси того, що буксирує.',
 1029:'Приклад зчіпного пристрою. Його справність, заводське встановлення та відповідність состава перевіряються окремо.',
 1183:'Несправний тягово-зчіпний пристрій: подальший рух заборонено.'
}


def compile_review():
 data=json.loads((RUN/'inventory.json').read_text(encoding='utf8'))
 pilot={q['question_id'] for q in json.loads((ROOT/'docs/illustrations/explanation-pilot-300.json').read_text(encoding='utf8'))['questions']}
 no_image=json.loads((RUN/'expanded-no-image-proposals.json').read_text(encoding='utf8'))
 choices=json.loads((RUN/'expanded-choices.json').read_text(encoding='utf8'))
 by_question={no_image[int(index)-1]['id']:ids for index,ids in choices.items()}
 artwork={a['id']:a for a in data['artwork']};rows=[]
 for q in data['questions']:
  if q['status']!='verified' or q['id'] in pilot:continue
  selected=by_question.get(q['id'],[])
  if selected:reason='selected';note='Зіставлено запитання, усі варіанти попереднього підтвердженого пояснення, точний нормативний блок і самі оригінали. Окремо перевірено тип сигналу, напрямки, умови, числові межі та винятки. Добір за явними ID після візуального перегляду.'
  elif q['images']:reason='existing_question_image';note='Збережено зображення самого запитання. Додаткова інша дорожня сцена не додається без підтвердження конкретних траєкторій, сигналів і пріоритетів; повтор вихідного зображення в поясненні не потрібний.'
  elif not any(r['artwork_ids'] for r in q['rules']):reason='no_exact_block_artwork';note='Немає погодженої ілюстрації у точних підтверджених нормативних прив’язках цього запитання.'
  else:reason='no_scenario_match';note='Після зіставлення залишено текст: зображення того самого блоку не пояснює конкретну умову, виняток, момент дії або тип транспортного засобу без ризику підміни ситуації.'
  selections=[]
  for position,identity in enumerate(selected,1):
   a=artwork[identity];links=[r for r in q['rules'] if r['block_id']==a['block_id'] and identity in r['artwork_ids']]
   if len(links)!=1:raise ValueError(('Selection outside exact verified block',q['source_key'],identity))
   r=links[0];caption=CAPTIONS.get(identity,'Приклад застосування наведеного правила.')
   if r['section']==1 and ' - ' in r['body'] and identity not in CAPTIONS:caption=r['body'].split(' - ',1)[0].capitalize()+' — приклад до визначення ПДР.'
   selections.append({'illustration_id':identity,'block_id':r['block_id'],'locator':r['locator'],'section':r['section'],
    'point_code':a['point_code'],'block_sha256':r['block_sha256'],'application_sha256':text_sha(r['application_text']),
    'illustration_sha256':a['sha256'],'caption':caption,'position':position,'source_url':a['source_url'],
    'width':a['width'],'height':a['height']})
  rows.append({'question_id':q['id'],'source_key':q['source_key'],'category':q['source_key'].split(':')[0],
   'question_sha256':q['rules'][0]['question_sha256'] if q['rules'] else '',
   'revision_id':q['revision_id'],'review_sha256':proof_sha(q['evidence']),
   'decision':reason,'rationale':note,'question_image_ids':[i['id'] for i in q['images']],'selections':selections})
 result={'scope':'expanded','edition_date':'2026-10-14','permission_status':'confirmed_for_test_explanations',
  'review_method':'Exact verified blocks and saved question/answer review; 607 text-only questions individually compared; chosen originals visually inspected (16 contact sheets and 51 variant/SVG inspections). Existing question diagrams retained without an additional scene.',
  'questions':rows}
 LEDGER.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
 print('Expanded decisions',len(rows),dict(Counter(q['decision'] for q in rows)),'placements',sum(len(q['selections']) for q in rows))


def publish():
 ledger=json.loads(LEDGER.read_text(encoding='utf8'))
 assert ledger['permission_status']=='confirmed_for_test_explanations'
 live=json.loads((RUN/'browser/live-report.json').read_text(encoding='utf8'))
 assert live['passed'] and live['published_pilot'] and live['questions_checked']==300
 with ProjectPostgres().connect() as db,db.transaction():
  for q in ledger['questions']:
   current=question_snapshot(db,q['question_id'])
   review=db.execute('SELECT * FROM question_rule_review WHERE question_id=%s AND revision_id=%s',(q['question_id'],q['revision_id'])).fetchone()
   if not review or review['status']!='verified' or current['sha256']!=q['question_sha256'] or proof_sha(review['evidence'])!=q['review_sha256']:raise ValueError(('Stale proof',q['source_key']))
   for s in q['selections']:
    permission=db.execute('SELECT * FROM explanation_artwork_permission WHERE illustration_id=%s',(s['illustration_id'],)).fetchone()
    if not permission or not permission['allowed'] or permission['illustration_sha256']!=s['illustration_sha256']:raise ValueError(('Permission missing',s['illustration_id']))
    db.execute('''INSERT INTO explanation_illustration(question_id,revision_id,block_id,illustration_id,question_sha256,
     review_sha256,block_sha256,application_sha256,illustration_sha256,caption,rationale,position,review_status,stage,reviewed_by)
     VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'verified','expanded','codex-exact-block-visual-review')
     ON CONFLICT(question_id,illustration_id) DO UPDATE SET caption=excluded.caption,rationale=excluded.rationale,
     question_sha256=excluded.question_sha256,review_sha256=excluded.review_sha256,block_sha256=excluded.block_sha256,
     application_sha256=excluded.application_sha256,illustration_sha256=excluded.illustration_sha256,position=excluded.position''',
     (q['question_id'],q['revision_id'],s['block_id'],s['illustration_id'],q['question_sha256'],q['review_sha256'],s['block_sha256'],
      s['application_sha256'],s['illustration_sha256'],s['caption'],q['rationale'],s['position']))
 print('Published reviewed explicit expanded selections; question bank and existing rule evidence unchanged.')


if __name__=='__main__':
 import argparse
 parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('action',choices=['compile_review','publish']);args=parser.parse_args();globals()[args.action]()
