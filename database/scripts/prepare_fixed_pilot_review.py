"""Review every candidate and freeze the requested web research selection."""
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from author_notes_isolated import connect
from backend.app.explanations import ExplanationStore,question_snapshot

OUT=ROOT/'database/generated/pilot-fixed-45'
SELECTED={
 '1':{
  6:('Право переваги','Розрізнення продовження руху й маневру; кілька умов виконання вимоги дати дорогу.'),
  8:('Учасники руху','Уважне розмежування учасників руху та регулювальника; складені варіанти.'),
  13:('Переходи','Класифікація переходу при вимкненому світлофорі або миготінні жовтого.'),
  18:('Перехрестя','Аналіз схеми перехрестя й відмежування від виїзду з прилеглої території.'),
  22:('Оглядовість','Розпізнавання за ілюстрацією обмеженої оглядовості на відміну від погодної видимості.'),
  23:('Маневри','Аналіз траєкторій на схемі; розрізнення випередження, обгону й об’їзду.'),
  30:('Велосипедна інфраструктура','Врахування передбачених правилом винятків для різних учасників руху.'),
  31:('Небезпека','Поєднання зовнішньої дорожньої небезпеки з небезпекою через технічний стан.'),
  35:('Велосипедисти','Застосування винятку для дітей до семи років, а не абсолютної заборони.'),
  44:('Маса автомобіля','Розмежування технічно встановленої максимальної маси та фактичного навантаження.'),
  45:('Вимушена зупинка','Класифікація кількох різних причин вимушеної зупинки.'),
  46:('Маршрутні ТЗ','Важливість установленого маршруту та місць посадки, а не тільки типу ТЗ.'),
  51:('Елементи дороги','Призначення розділювальної смуги й допустиме використання за наявності тротуару.'),
  75:('Колона','Одночасне врахування кількості ТЗ, організації руху й режиму світлових приладів.'),
  79:('Швидкість','Відмінність безпечної швидкості від мінімальної або формально дозволеної.'),
 },
 '2':{
  1:('ДТП: виняткова ситуація','Послідовність дій, коли неможливо викликати допомогу чи передати потерпілого іншим.'),
  5:('Пільги й таблички','Сумісне застосування знака заборони, таблички та спеціальних винятків за ілюстрацією.'),
  8:('Пасивна безпека','Розрізнення засобів пасивної безпеки та схожого обладнання салону.'),
  9:('Документи','Повний перелік документів, електронні форми й відсутність вимоги медичної довідки.'),
  18:('Підготовка до виїзду','Технічна справність, комплектність і кріплення вантажу; відсікання хибного повного переліку.'),
  19:('Передача керування','Правильна категорія посвідчення для конкретного автомобіля проти віку чи сторонніх документів.'),
  20:('Права водія','Поєднання прав при зупинці та виняткових обставин запобігання загибелі.'),
  21:('Межі обов’язків','Відмежування належних обов’язків водія від повноважень затримувати інших осіб.'),
  22:('Категорія B','Спільне врахування маси, кількості місць і допустимого причепа.'),
  24:('Огляд поліцейським','Відмінність законної вимоги огляду від безумовного дозволу за будь-яких обставин.'),
  25:('Надання ТЗ: винятки','Порівняння дипломатичного, оперативного та звичайного транспорту.'),
  26:('Надання ТЗ: мета','Різні законні цілі надання автомобіля та обмеження щодо буксирування вантажними ТЗ.'),
  29:('Засоби зв’язку','Оцінка способу користування пристроєм, а не стажу або професії водія.'),
  33:('Залишення ТЗ','Одночасне забезпечення від самовільного руху та незаконного заволодіння.'),
  34:('Ремені: винятки','Розрізнення чинних винятків у населеному пункті та хибних пільг для таксі й навчання.'),
 }}
SIGN_IDS=[1100,1101,1102,1263,1275,1318,1361,1363,1365,1368,1369,1371,1374,1375,1376]


def main():
 candidates=json.loads((OUT/'bank-audit.json').read_text(encoding='utf-8'))
 authoritative=json.loads((OUT/'authoritative-topic-reconciliation.json').read_text(encoding='utf-8'))
 ordinary={q['id']:q for q in authoritative['ordinary']}
 groups=[]
 with connect() as c:
  for code,topic_id in (('1',66),('2',67),('33.2',278)):
   rows=[]
   chosen=[next(q for q in candidates if q['source_key']==f'{code}:{n}') for n in SELECTED[code]] if code!='33.2' else [ordinary[identity] for identity in SIGN_IDS]
   for index,item in enumerate(chosen,1):
    snapshot=question_snapshot(c,item['id'])
    assert ordinary[item['id']]['topic_code']==code,'Question outside its ordinary topic'
    explanation=ExplanationStore.reviewed_content(c,snapshot,None)
    assert explanation['status']=='ready',item['id']
    options=c.execute('SELECT ordinal,body,is_correct FROM practice_answer_option WHERE question_id=%s ORDER BY ordinal',(item['id'],)).fetchall()
    assert sum(option['is_correct'] for option in options)==1
    number=int(item['source_key'].split(':')[1])
    domain,reason=SELECTED[code][number] if code!='33.2' else ('Заданий користувачем набір','Фіксований PostgreSQL ID, остаточно заданий користувачем; належить звичайній темі 33.2.')
    rows.append({'position':index,'original_number':number,'id':item['id'],'source_key':item['source_key'],
      'body':ordinary[item['id']]['body'],'question_sha256':snapshot['sha256'],'images':len(snapshot['images']),
      'domain':domain,'rationale':reason,'difficulty':'editorial_medium_or_higher' if code!='33.2' else 'user_specified',
      'options':options,'explanation_status':explanation['status']})
   assert len(rows)==15 and len({row['id'] for row in rows})==15
   groups.append({'code':code,'topic_id':topic_id,'assignment_topic_code':'8.2' if code=='1' else code,'questions':rows})
 payload={'protocol':'pilot-18-v3','terms_version':'pilot-18-combined-v3-uk','approval_status':'prepared_for_deployment',
          'sign_numbering':'explicit PostgreSQL IDs supplied by the user; ordinary topic membership required',
          'candidates_reviewed':{'1':79,'2':37},'difficulty_note':'Редакторська оцінка; емпірична складність на репрезентативній вибірці не встановлена.',
          'topics':groups}
 destination=ROOT/'backend/app/study_fixed_questions.json'
 destination.write_text(json.dumps(payload,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
 selected={q['id'] for group in groups for q in group['questions']}
 audit=[]
 for q in candidates:
  if q['topic_id'] not in (66,67):continue
  audit.append({'source_key':q['source_key'],'id':q['id'],'body':q['body'],'selected':q['id'] in selected,
    'decision':'Включено: див. індивідуальне обґрунтування у списку.' if q['id'] in selected else
      'Виключено: просте відтворення визначення, очевидна заборона або зміст уже охоплено складнішим/ілюстрованим запитанням набору.'})
 (OUT/'all-candidate-decisions.json').write_text(json.dumps(audit,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
 lines=['# Фіксований набір дослідження: 45 запитань','',
  'Остаточний набір pilot-18-v3, підготовлений до розгортання. Джерело — виключно відповідні звичайні тематичні тести категорії B. Розглянуто 79 кандидатів теми 1 і 37 теми 2 разом із варіантами відповідей. Для кожного вибраного запитання перевірено єдину правильну відповідь та готовий payload пояснення. Складність — редакторська оцінка, а не підтверджена психометрична характеристика.','',
  'Тема 33.2 зафіксована саме за 15 PostgreSQL ID, остаточно заданими користувачем. Номери з інших тем виключені. `source_key` — незмінний номер картки вихідного банку; ID не обчислюється з позицій. Тексти відповідають чинній вебпроєкції банку.','']
 for group in groups:
  lines+=['## Тема '+group['code'],'','| № у новому тесті | Початковий № | PostgreSQL ID | source_key | Текст | Обґрунтування | Ілюстрації |','|---|---|---|---|---|---|---|']
  for q in group['questions']:
   lines.append('| '+' | '.join(str(q[key]).replace('|','\\|').replace('\n',' ') for key in ('position','original_number','id','source_key','body','rationale','images'))+' |')
  lines.append('')
 lines+=['## Перехід без скидання','',
  'Старі v1/v2 проходження та поведінкові події зберігаються під своїми версіями. Для нової методики застосовується окрема версія v3 і нова самостійна згода учасника; попередня анкета повторно не заповнюється. Початкові 54 записи призначень залишаються незмінними як слоти порядку та алгоритмів; активне представлення v3 замінює тему 8.2 на 1 у тому самому слоті. Старі відповіді не переносяться й не враховуються при доборі або вимірюваннях v3. Нові 45 запитань потрібно пройти окремо. Відкладеного контролю немає.','',
  'Звірка Azure до підготовки набору виявила завершені 37+7+32 запитання v2 та незавершене проходження v1 одного учасника. Вони залишаються у відповідній історії. Пакет готується локально; його публікація ще не виконана.']
 (ROOT/'docs/study-pilot-v3-question-selection.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
 print(json.dumps({'selection':str(destination.relative_to(ROOT)),'questions':45,'sign_ids':[q['id'] for q in groups[2]['questions']]}))


if __name__=='__main__':main()
