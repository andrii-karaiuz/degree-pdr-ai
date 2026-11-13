"""Verify immutable baseline and export a supplemental review report/remaining queue."""
import argparse,csv,json
from collections import Counter
from datetime import datetime,timezone
from import_official import ROOT,local_path,sha,write_json


def load(path):
    return json.loads(path.read_text(encoding='utf-8'))


def require(condition,message):
    if not condition:raise ValueError(message)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--work',default='ocr-review')
    parser.add_argument('--bank',default='full-bank')
    parser.add_argument('--out',required=True,help='New directory beneath database/generated')
    args=parser.parse_args();work=local_path(args.work);bank=local_path(args.bank);out=local_path(args.out)
    baseline=load(work/'baseline-files.json');unchanged={}
    for folder,files in baseline.items():
        files={name.replace('\\','/'):digest for name,digest in files.items()}
        root=ROOT/'database/generated'/folder
        current={str(p.relative_to(root)).replace('\\','/'):sha(p) for p in root.rglob('*') if p.is_file()}
        require(current==files,f'Baseline files changed: {folder}')
        unchanged[folder]=len(files)
    bank_report=load(bank/'report.json');questions={};truth={}
    for section in bank_report['sections']:
        for q in load(ROOT/section['json'])['questions']:
            questions[q['source_key']]=q
            if q.get('correct_ordinal') is not None:truth[q['source_key']]=q['correct_ordinal']
    require(len(questions)==2332 and len(truth)==211,'Unexpected baseline counts')
    controls=load(work/'controls.json')
    require({r['source_key']:r['answer'] for r in controls}==truth and len(controls)==211,'Control answers mismatch')
    first=load(ROOT/'database/generated/section-1/key-review.json')
    for row in first['rows']:
        for n,a in zip(row['question_numbers'],row['correct_ordinals'],strict=True):
            require(truth[f'1:{n}']==a,'Section 1 provenance mismatch')
    for folder in ['sections-2-3','sections-4-6']:
        approved=load(ROOT/'database/generated'/folder/'verified-key.json')
        require(approved['document_hashes']==bank_report['source_hashes'],'Provenance PDF mismatch')
        for section,records in approved['sections'].items():
            for n,r in records.items():
                require(r['confirmed'] and r['printed_question_number']==int(n) and truth[f'{section}:{n}']==r['correct_ordinal'],'Provenance number/answer mismatch')
    additional=load(bank/'visual-approvals.json')
    require(additional['source_hashes']==bank_report['source_hashes'],'Extra provenance PDF mismatch')
    for key,r in additional['records'].items():
        require(r['confirmed'] and truth[key]==r['correct_ordinal'] and r['printed_question_number']==questions[key]['question_number'],'Extra provenance mismatch')
        require(sha(bank/r['scan_path'])==r['scan_sha256'],'Extra provenance evidence changed')
    for r in controls:
        require(sha(ROOT/r['image'])==r['image_sha256'],'Control evidence changed')
        qb,ab=r['question_bbox_px'],r['answer_bbox_px']
        require(abs(qb[0]+qb[2]-ab[0]-ab[2])<=2 and qb[3]<ab[1],'Control column shift')
    latest={};events=list((work/'review-events').glob('*.json'))
    for path in events:
        e=load(path);key=e['source_key'];q=questions[key]
        require(key not in truth,'Baseline approval changed')
        require(e['action']=='confirm' and e['method']=='explicit_visual_review','Unverified review event')
        require(e['identity_checked'] is True and e['answer_read_from_scan'] is True,'Missing attestations')
        require(e['source_hashes']==bank_report['source_hashes'],'Review source PDF mismatch')
        require(sha(ROOT/e['question_json'])==e['question_json_sha256'] and sha(ROOT/e['scan_path'])==e['scan_sha256'],'Review evidence changed')
        require(e['correct_ordinal'] in [o['ordinal'] for o in q['options']] and not q.get('unlabeled_options'),'Invalid answer option')
        qb,ab=e['evidence']['question_bbox_px'],e['evidence']['answer_bbox_px']
        require(qb[3]<=ab[1] and abs(qb[0]+qb[2]-ab[0]-ab[2])/2<=max(qb[2]-qb[0],ab[2]-ab[0])*.6,'Review column mismatch')
        if key not in latest or e['created_at']>latest[key]['created_at']:latest[key]=e
    for kind,source in [('questions',bank/'pages/source.json'),('answers',bank/'key/source.json')]:
        require(sha(ROOT/load(source)['path'])==bank_report['source_hashes'][kind],'Original PDF changed')
    pending=[r for r in load(bank/'manual-review.json') if r['source_key'] not in latest]
    require(len(pending)+len(latest)+len(truth)==len(questions),'Remaining queue count mismatch')
    bench=load(work/'benchmark.json')
    require(bench['policy']['automatic_confirmation_enabled'] is False,'Unexpected automatic approval policy')
    methods=[]
    for m in bench['methods']:
        methods.append({k:m[k] for k in ['method','engine','metrics']})
    for name in ['benchmark-ink.json','benchmark-psm10.json']:
        m=load(work/name);methods.append({k:m[k] for k in ['method','metrics','exploratory_only']})
    stats={'questions':len(questions),'baseline_confirmed':len(truth),'additional_visual_confirmations':len(latest),
           'additional_automatic_confirmations':0,'total_confirmed':len(truth)+len(latest),'remaining_manual_review':len(pending)}
    provenance=load(work/'provenance-audit.json')
    verification={'unchanged_baseline_file_counts':unchanged,'baseline_hashes_identical':True,
                  'control_answers_match_provenance':True,'control_cell_columns_valid':True,
                  'prior_extra_15_evidence_hashes_valid':True,'supplemental_evidence_hashes_valid':True,
                  'source_pdf_hashes_valid':True,'event_count':len(events),'unique_supplemental_reviews':len(latest)}
    report={'created_at':datetime.now(timezone.utc).isoformat(),'stats':stats,'provenance':provenance,
            'verification':verification,'methods':methods,'automatic_policy':bench['policy'],
            'reviewer':'Codex visual review; not a claim of independent human verification',
            'limitations':['Full-bank edition identity remains unproven; only structural and per-record source checks.',
                           '211 controls are clustered in early sections; they do not represent all scan qualities.',
                           'Exploratory PSM10 and ink-isolation methods require fresh independent validation.',
                           f'Remaining {len(pending)} are unconfirmed; this queue is not a count of wrong answers.',
                           'Baseline full-bank report deliberately remains at 211; apply supplemental reviews as an overlay.']}
    out.mkdir(parents=True,exist_ok=False)
    write_json(out/'report.json',report);write_json(out/'verification.json',verification)
    write_json(out/'supplemental-approvals.json',{'stats':stats,'baseline_modified':False,'supplemental_reviews':list(latest.values())})
    write_json(out/'remaining-review.json',pending)
    with (out/'remaining-review.csv').open('x',encoding='utf-8-sig',newline='') as stream:
        writer=csv.writer(stream);writer.writerow(['source_key','source_pages','reasons','json'])
        for r in pending:writer.writerow([r['source_key'],','.join(map(str,r['source_pages'])),';'.join(r['reasons']),r['json']])
    text=['# Перевірка OCR офіційного ключа ПДР','',
          'Контроль: 211 раніше візуально звірених відповідей; 132 для розробки (розділи 1–3), 79 відкладених (4–7, 8.2). Нерозпізнані значення враховано як невдачі. Це не репрезентативна вибірка всього банку.','',
          '| Метод | Відповідь / 79 | Номер і відповідь / 79 | Відповідь / 211 | Номер і відповідь / 211 |',
          '|---|---:|---:|---:|---:|']
    for m in methods:
        h=next(x for x in m['metrics'] if x['split']=='holdout');a=next(x for x in m['metrics'] if x['split']=='all')
        text.append(f"| {m['method']}{' (дослідний)' if m.get('exploratory_only') else ''} | {h['answer_correct']}/79 ({h['answer_accuracy']:.2%}) | {h['pair_correct']}/79 ({h['pair_accuracy']:.2%}) | {a['answer_correct']}/211 ({a['answer_accuracy']:.2%}) | {a['pair_correct']}/211 ({a['pair_accuracy']:.2%}) |")
    reviewed_keys=', '.join(sorted(latest,key=lambda k:(tuple(map(int,k.split(':')[0].split('.'))),int(k.split(':')[1]))))
    text.extend(['','## Результат','',f"Додатково підтверджено візуально: {len(latest)} ({reviewed_keys}). Автоматично: 0. Разом: {len(truth)+len(latest)} / {len(questions)}; залишилося {len(pending)}.",
                 '','211 = 196 (розділи 1–6) + 8 (7:1–8) + 7 (8.2:1–7). Відповіді та хеші попередніх доказів збігаються. Попередні рецензії виконані Codex, не позначені як незалежна перевірка людиною.',
                 '',f"Усі {sum(unchanged.values())} файлів захищених попередніх результатів незмінні за SHA-256. Події перевірки: {len(events)}, унікальних записів: {len(latest)}.",
                 '','## Надійність і зміщення','',
                 'Згода RapidOCR + Tesseract при порозі 0,90 дала 8/79 прийнятих пар без помилок. Це менше за попередньо визначений мінімум 50 прийнятих контрольних прикладів; автоматичне підтвердження вимкнено. Навіть цей мінімум сам собою не доводив би надійність для інших сторінок.',
                 '','Висока впевненість помиляється: Tesseract original прочитав номер 2 як 9 (4:2); CLAHE/OTSU прочитав відповідь 5 як 4 (4:7), обидва результати понад 0,90. Потрібні правильний заголовок розділу, точний друкований номер, одна колонка, однозначна цифра, узгодження незалежних методів і відсутність структурних проблем.',
                 '','На 211 контрольних записах системного зміщення не знайдено: координати номера й відповіді в одній колонці. У першому розділі є порожня комірка після №21; її пропущено за друкованими номерами. Решта банку ще не пройшла таку перевірку.',
                 '','## Якість скану','',
                 'Порівняно оригінал, вирівнювання, CLAHE, Otsu, адаптивну бінаризацію, збільшення 3×/4×, виділення компонентів цифр, Tesseract PSM 7/8/10/13. Збільшення не повертає втраченої деталізації; агресивна бінаризація може стирати тонкі штрихи. Сітка, бліді цифри, нечіткі багаторозрядні номери та невпевнені заголовки обмежують зіставлення.',
                 '','Сторінка 8: нахил близько 0,95°, горизонтальних ліній 0 → 58 після вирівнювання, 61 після контрастування/бінаризації. Сторінка 11: сітку не відновлено (0). Це кількість виявлень, не підтвердження правильності сегментації. Відомі координати комірок придатні для окремого OCR цифр; непевну сітку треба виділити вручну.',
                 '','Raw confidence RapidOCR у pinned-декодері 1.2.3 занижений через додавання 1e-50 у середнє. Адаптер зберігає raw і кориговану оцінки; жодна з них не є каліброваною ймовірністю.',
                 '','## Інструмент і перевірки','',
                 'Локальний переглядач: `python database/scripts/review_tool.py`, http://127.0.0.1:8765. Показує заголовок розділу, друкований номер, відповідь, контекст рядка й OCR-підказку. Дозволяє виправлення, пропуск, клавіатурне підтвердження, ручні прямокутники та експорт рецензій. Записи з невизначеними номерами варіантів блокуються.',
                 '','Браузерні перевірки Edge/Playwright: підтвердження 16 записів, захист старих даних, відмова без відповіді/відміток, ручне виділення, експорт, перемикання під час повільного завантаження, скидання відміток після зміни комірки. JavaScript-помилок не виявлено. Деталі: `../browser-smoke.json`, `../browser-regressions.json`.',
                 '','Джерела, попередній банк, події та експорт залишаються поза Git. Імпорт PostgreSQL, commit і push не виконувалися.','',
                 '## Наступний крок','',
                 'Перевіряти решту ключа у переглядачі пакетами з різних сторінок; створити новий незалежний контрольний набір зі складних/пізніх сканів. Для сторінки 11 — ручне виділення або якісніший офіційний скан. Повторно оцінити ансамбль на новому контролі, перш ніж дозволяти автоматичне підтвердження. Повна сумісність редакцій і права на публікацію залишаються окремими невирішеними питаннями.',''])
    (out/'REPORT.md').write_text('\n'.join(text),encoding='utf-8')
    print(json.dumps({'stats':stats,'verification':verification},ensure_ascii=False,indent=2))


if __name__=='__main__':main()
