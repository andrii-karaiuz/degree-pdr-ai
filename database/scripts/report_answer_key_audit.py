"""Report confirmed defects separately from OCR errors and unresolved semantics."""
import html,json,os
from pathlib import Path
from local_postgres import ROOT
from audit_answer_keys import OUT,BANK
from transcribe_video_pilot import atomic_json

def main():
    before=json.loads((OUT/'database-before.json').read_text(encoding='utf8'))
    bank=json.loads((BANK/'bank.json').read_text(encoding='utf8'));records={q['source_key']:q for q in bank['records']}
    risks=json.loads((ROOT/'database/generated/pdr-candidate-review/20261114/conflicts.json').read_text(encoding='utf8'))
    registry=json.loads((ROOT/'database/generated/expert-review/20261114/teacher/registry.json').read_text(encoding='utf8'))
    oldopts={}
    for o in before['answer_option']:
        if o['is_correct']:oldopts[o['question_id']]=o['ordinal']
    reg={r['question']['source_key']:r for r in registry['records']}
    ids={q['source_key']:q['id'] for q in before['question']}
    cases=[]
    decisions={
      '33:293':('confirmed_key_error_corrected',5,'Помилка локального explicit_visual_review: надруковану 5 помилково внесено як 3; оригінальний PDF правильний. Знак №5 — 3.34, №3 — заборона стоянки в парні числа.'),
      '55:4':('confirmed_key_conflict_with_local_revision',4,'Пункти 9.8 в та абзац про ДХВ за межами населених пунктів підтверджують одночасно варіанти 2 і 3; правильна комбінована відповідь 4. Офіційний PDF-ключ містить 2; це не доведена помилка імпорту. НЕ ВИПРАВЛЕНО.'),
      '56:17':('confirmed_key_conflict_with_local_revision',1,'19.1 а і в у темну пору доби вимагають ближнє/дальнє світло на тягачі й габаритні на причепі. Протитуманні замість основних дозволені приміткою лише за недостатньої видимості, якої в умові немає. Правильний варіант 1; збережено 4. НЕ ВИПРАВЛЕНО.'),
      '52:53':('obsolete_options_no_valid_current_key',None,'Таблиця 22.5 а задає довжину маршрутного транспортного засобу 18,75 м. Усі запропоновані пороги 21–25 м не відповідають цьому нормативу; замінювати 5 на інший наявний варіант немає підстав. Потрібне рішення щодо тексту/варіантів, НЕ ВИПРАВЛЕНО.'),
      '33:149':('obsolete_illustration_not_proven_key_error',None,'Ілюстрація містить старий сезонний строк світла, тоді як локальний 9.8 має цілорічну вимогу. Відповідь описує зображений знак; це дефект актуальності ілюстрації, не доведена помилка ordinal. НЕ ВИПРАВЛЕНО.')}
    for risk in risks:
        key=risk['source_key'];q=records[key];status,expected,reason=decisions.get(key,('requires_individual_confirmation',None,risk['detail']))
        r=reg[key]
        cases.append({'source_key':key,'text':q['body'],'saved_key_before':oldopts[ids[key]],'saved_key_now':q['correct_ordinal'],
            'proposed_key':expected,'status':status,'reason':reason,'options':q['options'],'images':q['images'],
            'source_pages':q['source_pages'],'answer_source_page':q['answer_source_page'],
            'sources':r['sources'],'previous_review':risk,'independent_expert_confirmation':False})
    for key,r in reg.items():
        if r['queue']!='external_source_conflict':continue
        q=records[key];cases.append({'source_key':key,'text':q['body'],'saved_key_before':q['correct_ordinal'],'saved_key_now':q['correct_ordinal'],
            'proposed_key':None,'status':'external_source_conflict_needs_confirmation','reason':r['reason'],
            'options':q['options'],'images':q['images'],'source_pages':q['source_pages'],'answer_source_page':q['answer_source_page'],
            'sources':r['sources'],'independent_expert_confirmation':False})
    result={'total_bank_records':2332,'core_questions':2330,'additional_external_practice_questions':2,
      'confirmed_wrong_option_keys_found':3,'corrected_option_keys':1,'confirmed_wrong_option_keys_not_changed':2,
      'obsolete_question_without_valid_current_option':1,'obsolete_illustration_not_counted_as_wrong_key':1,
      'remaining_unconfirmed_cases':18,'reported_cases':len(cases),'only_authorized_key_changed':'33:293',
      'other_keys_automatically_changed':0,'historical_results_recalculated':False,
      'whole_bank_structural_audit_complete':True,'ocr_source_cells_attempted':2330,
      'ocr_disagreements_visually_reviewed':184,'ocr_false_positives':183,
      'exact_total_semantic_errors_in_entire_bank_known':False,
      'limitation':'Перевірено структуру/проходження джерел для всього банку, повторне OCR та 184 розбіжності, усі 23 відомі конфлікти. Повної повторної змістовної експертизи всіх 2332 дорожніх ситуацій не виконано; відсутність OCR-розбіжності не доводить правильність ключа.',
      'cases':cases}
    atomic_json(OUT/'findings.json',result)
    header='''Аудит ключів 16.11.2026: підтверджено 3 неправильні ключі (33:293, 55:4, 56:17). Виправлено лише 33:293. Окремо: 52:53 не має правильного варіанта за редакцією 14.10.2026; 33:149 має застарілу ілюстрацію. Ще 18 випадків потребують підтвердження. Це встановлений мінімум, не сертифікація відсутності інших змістовних помилок.

Охоплення: 2332 записи (2330 основних + 2 зовнішні practice). Звірено всі ключі/варіанти та SHA з поточним імпортним пакетом, декодування й прив’язки всіх 1166 запитань з ілюстраціями; структурних розходжень до виправлення не знайдено. Незалежний Tesseract у режимах 7 і 13 повторно прочитав 2330 комірок. Переглянуто всі 184 розбіжності: 183 помилки OCR, 1 помилка локального ключа. Лише 252 пари номер+відповідь повністю збіглися в обох режимах; це обмеження OCR, не доказ коректності решти.

Резервна копія: before-correction.dump, SHA/розмір у backup.json. Попередні похідні файли: derived-before, контрольні суми у derived-backup-manifest.json. Незмінність 8 попередніх learning_attempt для 33:293 підтверджено в тій самій транзакції. Старі результати не перераховано.

Регресія: імпорт старого ключа 3 для 33:293 відхиляється навіть після нового підписання JSON. Публікацію кандидатного пояснення не погоджували автоматично.

Важливо про старий валідатор: prepare_bank з bank_adapter не підтримує поточний формат quality-release. Його повторний запуск окремо зафіксував 3 несумісності формату й 16 записів з відмінностями від сирого extraction (canonical-source-revalidation.json). Це не 16 доведених неправильних ключів: є раніше зафіксовані виправлення тексту/підписів/ілюстрацій. Чинний validate_bundle для пакета на 2332 записи проходить. Повторний повний імпорт не виконувався.

HTML-реєстр збережено в поточному дизайні. Новий dataset_id захищає від перенесення погодження старого ключа на виправлене питання. Старий браузерний кеш не видалявся. JSON-рішення можна явно перенести migrate_corrected_key_decisions.py у НОВИЙ файл: текст/нотатки зберігаються, статус лише 33:293 стає pending. Інші 467 карток незмінні. Старі PDF, review-events і попередні звіти — історичні докази; їх не переписано.
'''
    lines=['# Аудит правильних відповідей','',header,'','| Номер | Було → зараз | Імовірно правильно | Статус |','|---|---|---|---|']
    for x in cases:lines.append(f"| {x['source_key']} | {x['saved_key_before']} → {x['saved_key_now']} | {x['proposed_key'] or 'не визначено'} | {x['status']} |")
    blocks=[]
    for x in cases:
        text=f"{x['source_key']}: {x['text']}\nЗбережений ключ: {x['saved_key_before']} → {x['saved_key_now']}; пропозиція: {x['proposed_key']}.\n"+x['reason']
        blocks.append('<section><h2>'+html.escape(x['source_key'])+'</h2><p>'+html.escape(text)+'</p><ol>'+''.join('<li>'+html.escape(o['body'])+(' [збережений ключ]' if o['is_correct'] else '')+'</li>' for o in x['options'])+'</ol>')
        for i in x['images']:
            blocks.append('<img style="max-width:100%;height:auto" src="'+html.escape(os.path.relpath(ROOT/i['path'],OUT).replace('\\','/'))+'">')
        blocks.append('<pre>'+html.escape(json.dumps(x['sources'],ensure_ascii=False,indent=2))+'</pre></section>')
        lines+=['',f"## {x['source_key']}",'',text,'',f"Сторінки запитання: {x['source_pages']}; ключа: {x['answer_source_page']}.",'']
        for im in x['images']:lines.append(f"![Оригінал]({os.path.relpath(ROOT/im['path'],OUT).replace(chr(92),'/')})")
    (OUT/'REPORT.md').write_text('\n'.join(lines)+'\n',encoding='utf8')
    (OUT/'REPORT.html').write_text('<!doctype html><meta charset="utf-8"><title>Аудит ключів</title><style>body{max-width:1000px;margin:2em auto;padding:1em;font:16px system-ui}pre{white-space:pre-wrap}section{border-top:1px solid #ccc;margin-top:2em}p{white-space:pre-wrap}</style><h1>Аудит ключів</h1><p>'+html.escape(header)+'</p>'+''.join(blocks),encoding='utf8')
    doc=ROOT/'docs/answer-key-audit-20261116.md'
    doc.write_text('# Перевірка ключів 16.11.2026\n\n'+header+'\n\n[Усі 23 випадки: текст, варіанти, зображення та докази](../database/generated/answer-key-audit/20261116/REPORT.html).\n\n[Машинний звіт](../database/generated/answer-key-audit/20261116/findings.json).\n\nCommit і push не виконувалися.\n',encoding='utf8')
    print({k:v for k,v in result.items() if isinstance(v,(int,bool))})

if __name__=='__main__':main()
