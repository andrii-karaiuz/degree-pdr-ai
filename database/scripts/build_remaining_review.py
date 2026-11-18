"""Build only the remaining manual queue, preserving the supplied decisions."""
import copy,json,re,sys
from datetime import datetime,timezone
from pathlib import Path
from collections import Counter
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'database/scripts'))
from review_publication import OUT,EXPORT,sha,text_sha,canonical,write
UI=ROOT/'database/review-ui'

def build():
    original=json.loads((UI/'data.json').read_text(encoding='utf8'))
    supplied=json.loads((OUT/'validated-decisions.json').read_text(encoding='utf8'))
    raw=json.loads(EXPORT.read_text(encoding='utf8'))
    plan=json.loads((OUT/'publication-plan.json').read_text(encoding='utf8'))
    prepared=json.loads((OUT/'manual-prepared.json').read_text(encoding='utf8'))
    ids=set(plan['manual_queue_ids']);data=copy.deepcopy(original)
    assert len(ids)==len(plan['manual_queue_ids'])==94
    data['questions']=[q for q in data['questions'] if q['id'] in ids]
    data['dataset_id']=text_sha(canonical({'format':'remaining-review/1','export':sha(EXPORT),'question_ids':sorted(ids)}))
    data['editorial_revision']='remaining-20261117-1'
    data.pop('compatibility',None)
    data['initial_decisions']={}
    data['initial_last_question_id']=raw['payload']['last_question_id']
    data['origin']={'decision_file':EXPORT.name,'decision_file_sha256':sha(EXPORT),'original_dataset_id':original['dataset_id'],
        'published_manual_count':219,'automatic_no_image_count':155,'manual_queue_count':94}
    for q in data['questions']:
        decision=copy.deepcopy(supplied['decisions'][str(q['id'])])
        assert decision['status']!='approved'
        q['personal_review_enabled']=True
        if q['source_key'] in prepared:
            edit=prepared[q['source_key']];q['proposal']['text']=edit['text'];q['sources'].append(edit['source'])
            assert q['approval_blocked'],'Supplementation must never remove a block'
            # Refresh an untouched empty default only. Rejected or manually edited
            # final text remains exactly as supplied by the owner.
            if decision['status']=='unreviewed' and decision['updated_at'] is None and not decision['final_explanation'].strip():
                decision['final_explanation']=edit['text']
        if not any(s.get('source_url') for s in q['sources']):
            extra={
                '35:20':('Highway Code, правило 119: занесення','https://www.gov.uk/guidance/the-highway-code/general-rules-techniques-and-advice-for-all-drivers-and-riders-103-to-158'),
                '49:36':('Ford: дії при неправильному пальному','https://www.ford.com.au/support/how-tos/more-vehicle-topics/fuel-and-fuel-economy/what-should-i-do-if-i-filled-up-with-incorrect-fuel-in-my-ford'),
                '53:22':('Brembo: перевірка та заміна гальмових колодок','https://asia.bremboparts.com/america/en/support/car/car-fitting/instructions-for-replacing-brake-rotors-and-pads-greenance-kit-327212'),
                '53:37':('Michelin: камерні TT та безкамерні TL шини','https://www.michelinman.com/motorcycle/tips-and-advice/how-to-choose-the-right-motorcycle-tire/how-to-choose-motorcycle-inner-tube')}
            title,url=extra[q['source_key']]
            q['sources'].append({'kind':'external','label':title,'source_title':title,
                'source_url':url,
                'source_section':'Профільне пояснення технічного принципу; не знімає зазначену суперечність ключа або умов застосування.',
                'body':'','block_id':0,'locator':''})
        assert q['proposal']['text'].strip() and len(q['proposal']['text'].split('\n\n'))>=2,q['source_key']
        if q['approval_blocked']:
            q['publication_conflict_text']=(q['proposal']['text'].split('\n\n')[-1]+'\n\n'+q.get('editorial_notes','')) if q['editorial_status']=='conflict' else q.get('editorial_notes') or q['reason']
        decision.update(personal_answer_ordinal=None,personal_rationale='',personal_recorded_at=None)
        data['initial_decisions'][str(q['id'])]=decision
    q=next(q for q in data['questions'] if q['source_key']=='51:41')
    assert data['initial_decisions'][str(q['id'])]['final_explanation']==supplied['decisions'][str(q['id'])]['final_explanation']
    assert data['initial_decisions'][str(q['id'])]['status']=='rework'
    html=(UI/'index.html').read_text(encoding='utf8')
    html=html.replace('<title>','<title>Решта ручної перевірки · ',1)
    html=html.replace('Перевірка пояснень</','Ручна перевірка · 94 запитання</',1)
    html=html.replace('Це робоча перевірка, не публікація.','Уже погоджені та автоматично погоджені пояснення вилучено з цієї черги.',1)
    html=html.replace('Зелений варіант показує ключ із банку. Ваші рішення не змінюють запитання, правильні відповіді або PostgreSQL.',
        'Зелений варіант — чинний ключ банку. Особисте рішення та кнопки зберігають локальний запис; суперечність джерелам залишається блокуванням публікації.',1)
    html=html.replace('<section id="proposalSection"','<section id="publicationConflict" class="notice warning" hidden><h2>Невирішена суперечність / блокування</h2><p id="publicationConflictText" class="prose"></p></section><section id="proposalSection"',1)
    personal='''<section id="personalSection" class="card-section" hidden><h2>Моє особисте рішення щодо ключа</h2>
<p class="muted">Це ваша аргументована позиція. Вона не змінює ключ і не знімає блокування публікації.</p>
<label for="personalAnswer">Обраний мною правильний варіант</label><select id="personalAnswer"></select>
<label for="personalRationale">Обов’язкове обґрунтування</label><textarea id="personalRationale" rows="5" minlength="25" placeholder="Поясніть свій висновок і, за можливості, наведіть джерело…"></textarea>
<button id="recordPersonal" class="button" type="button">Зберегти особисте рішення</button><p id="personalStatus" role="status"></p></section>'''
    html=html.replace('<section class="card-section decision-section">',personal+'<section class="card-section decision-section">',1)
    # Inherited markup has the details closing tag adjacent to this section.
    if 'id="personalSection"' not in html:
        html=html.replace('<section class="card-section decision-section"',personal+'<section class="card-section decision-section"',1)
    assert 'id="personalSection"' in html and 'id="publicationConflict"' in html
    html=html.replace('Редагуйте лише те, з чим не погоджуєтеся. Оригінальні тексти вище залишаються незмінними.',
        'Навчальний текст уже підготовлено. Ваші попередні ручні редакції та відхилення збережено; нове погодження не виконує автоматичної публікації.',1)
    m=re.search(r'(<script id="review-data" type="application/json">)(.*?)(</script>)',html,re.S)
    encoded=json.dumps(data,ensure_ascii=False,separators=(',',':')).replace('<','\\u003c')
    html=html[:m.start(2)]+encoded+html[m.end(2):]
    scripts=list(re.finditer(r'<script>(.*?)</script>',html,re.S));assert len(scripts)==2
    for m,name in reversed(list(zip(scripts,('model.js','app.js')))):
        html=html[:m.start(1)]+(UI/name).read_text(encoding='utf8')+html[m.end(1):]
    (UI/'manual-review-remaining.html').write_text(html,encoding='utf8')
    write(UI/'manual-review-remaining.json',data)
    full=copy.deepcopy(raw)
    auto={r['question_id'] for r in plan['records'] if r['evidence']['approval_kind']=='authorized_automatic_no_image'}
    for d in full['payload']['decisions']:
        if d['question_id'] in auto:
            stamp=next(r['reviewed_at'] for r in plan['records'] if r['question_id']==d['question_id'])
            d['status']='approved';d['updated_at']=datetime.fromisoformat(stamp).astimezone(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00','Z')
    # This is a new private merged export; the owner's original stays byte-identical.
    # Sign with the same JS canonicalizer, which deliberately preserves timestamp strings.
    write(OUT/'consolidated-decisions-unsigned.json',full)
    report={'total':94,'blocked':sum(q['approval_blocked'] for q in data['questions']),
        'conflicts':sum(q['editorial_status']=='conflict' for q in data['questions']),
        'images':sum(bool(q['images']) for q in data['questions']),'supplemented':len(prepared),
        'empty_proposals':sum(not q['proposal']['text'] for q in data['questions']),
        'initial_statuses':dict(Counter(d['status'] for d in data['initial_decisions'].values())),
        'file':'database/review-ui/manual-review-remaining.html','dataset_id':data['dataset_id']}
    write(OUT/'manual-queue-build.json',report);print(json.dumps(report,ensure_ascii=False))

if __name__=='__main__':build()
