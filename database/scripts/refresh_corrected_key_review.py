"""Refresh only the corrected review card; preserve prior offline decisions separately."""
import copy,hashlib,json,re,zipfile
from local_postgres import ROOT
from transcribe_video_pilot import atomic_json
from correct_answer_33_293 import OUT,NOTE

def main():
    base=ROOT/'database/generated/expert-review/20261114'
    folder=base/'interactive-review'
    # Use the real existing package, not the obsolete builder/template combination.
    original=OUT/'derived-before/database/generated/expert-review/20261114/interactive-review/index.html'
    html=original.read_text(encoding='utf8');match=re.search(r'(<script id="review-data" type="application/json">)(.*?)(</script>)',html,re.S)
    data=json.loads(match[2]);previous_id=data['dataset_id']
    saved=json.loads((OUT/'database-correction.json').read_text(encoding='utf8'))['question_after']
    q=next(q for q in data['questions'] if q['id']==1359)
    old_sha=q['question_sha256'];q['options']=saved['options'];q['question_sha256']=saved['sha256'];q['reason']=NOTE
    q['risk']['classification']='resolved_authorized_key_correction';q['risk']['detail']=NOTE;q['risk']['key_ordinal']=5;q['risk']['bank_unchanged']=False
    q['proposal']['text']='ПДР 3.34: знак №5 на оригінальній ілюстрації забороняє зупинку. '+NOTE
    q['proposal']['note']='Ключ виправлено за першоджерелом. Пояснення залишається робочою редакцією для експертної перевірки.'
    data['dataset_id']=hashlib.sha256(json.dumps({k:v for k,v in data.items() if k!='dataset_id'},ensure_ascii=False,sort_keys=True).encode()).hexdigest()
    atomic_json(folder/'questions.json',data)
    encoded=json.dumps(data,ensure_ascii=False,separators=(',',':')).replace('<','\\u003c')
    (folder/'index.html').write_text(html[:match.start(2)]+encoded+html[match.end(2):],encoding='utf8')
    migration_path=OUT/'review-dataset-migration.json'
    aliases=json.loads(migration_path.read_text(encoding='utf8')).get('additional_dataset_migrations',{}) if migration_path.exists() else {}
    atomic_json(migration_path,{'previous_dataset_id':previous_id,'new_dataset_id':data['dataset_id'],
        'additional_dataset_migrations':aliases,
        'question_id':1359,'old_question_sha256':old_sha,'new_question_sha256':saved['sha256'],
        'other_cards_unchanged':467,'existing_browser_storage_deleted':False,
        'note':'Старі локальні рішення залишаються у старому dataset_id. Старі HTML/ZIP та вихідні файли збережено в derived-before. Для перенесення JSON використайте явний конвертер; погодження виправленого питання скидається до pending, текст і нотатки зберігаються.'})
    with zipfile.ZipFile(base/'interactive-review.zip','w',zipfile.ZIP_DEFLATED) as z:
        for p in folder.rglob('*'):
            if p.is_file():z.write(p,p.relative_to(base).as_posix())
    # Do not silently leave the downloadable teacher archive with the old key.
    rar=base/'teacher/teacher.rar'
    if rar.exists():
        with rar.open('rb') as f:magic=f.read(4)
        if magic.startswith(b'PK'):
            with zipfile.ZipFile(rar,'w',zipfile.ZIP_DEFLATED) as z:
                for p in (base/'teacher').rglob('*'):
                    if p.is_file() and p!=rar:z.write(p,p.relative_to(base/'teacher').as_posix())
        else:
            (base/'teacher/ARCHIVE-UPDATE.md').write_text('Архів teacher.rar є історичним. Актуальний реєстр має ключ 33:293 = 5; див. register.md та interactive-review.zip.\n',encoding='utf8')
    print('Updated existing HTML layout and all 468 cards; previous package backed up.')

if __name__=='__main__':main()
