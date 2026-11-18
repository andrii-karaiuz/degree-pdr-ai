"""Record the visual content review separately from OCR candidate discovery."""
import hashlib,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'database/scripts'))
sys.path.insert(0,str(ROOT))
from hardest_video_inventory import OUT,PRIVATE,VIDEOS,write
from backend.app.explanations import question_snapshot
from local_postgres import ProjectPostgres

def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()

# Decisions follow review of all screen contact sheets and 32 bank originals.
# An identical stem is never enough to override different options/graphics.
HOLDS={
 '33:143':'На кадрі та в банку відрізняються стрілки першого знака; потрібна перевірка редакції ілюстрації. Самого однакового формулювання недостатньо.',
 '33:207':'На відео серед варіантів є концентрація ДТП, у банку — затори; набори відповідей не тотожні.',
 '33:69':'На відео знак «Рух прямо», у записі банку — «Рух прямо або ліворуч». За схожим текстом не зіставлено.',
}
CORRECTIONS={'1:5':('1:38','Однакове формулювання, але точний набір і порядок варіантів кадру відповідає 1:38.'),
 '33:18':('33:68','На кадрі синій знак «Прямо або праворуч» і відповідні напрямки; схема 33:18 інша.')}

def build():
    bank={q['source_key']:q for q in json.loads((OUT/'bank-snapshot.json').read_text(encoding='utf8'))}
    rows=[];manual=[]
    for video in VIDEOS:
        info=json.loads((PRIVATE/video/'source.info.json').read_text(encoding='utf8'))
        video_sha=sha(PRIVATE/video/'source.mp4')
        for run in json.loads((OUT/(video+'-screen-runs.json')).read_text(encoding='utf8')):
            key=run['source_key'];e=run['evidence'];reason='Зіставлено формулювання, усі видимі варіанти та наявність/зміст оригінальної ілюстрації; перестановка варіантів у відео не змінює ключ банку.'
            if key in HOLDS:
                manual.append({'youtube_id':video,'seconds':run['first_sample'],'candidate':key,'reason':HOLDS[key],
                    'frame':e['frame'],'status':'manual_review','bank':bank[key]});continue
            if key in CORRECTIONS:key,note=CORRECTIONS[key];reason+=' '+note
            q=bank[key]
            rows.append({'question_id':q['id'],'source_key':key,'youtube_id':video,'video_title':info['title'],
                'start_seconds':int(run['first_sample']),'timestamp_kind':'verified_visible_frame',
                'first_appearance_bracket':[max(0,int(run['first_sample'])-30),int(run['first_sample'])],
                'frame':e['frame'],'frame_sha256':sha(ROOT/e['frame']),
                'video_sha256':video_sha,
                'source_url':'https://www.youtube.com/watch?v='+video,'review_status':'verified',
                'review_method':'codex_visual_text_options_image_review','independent_expert_review':False,
                'question_text':q['body'],'options':q['options'],'images':q['images'],'reason':reason})
    # Keep every source occurrence privately; the initial list uses first appearance.
    unique={}
    for r in rows:unique.setdefault(r['question_id'],r)
    seed=list(unique.values());n=len(seed)
    with ProjectPostgres().connect() as c,c.transaction():
        c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        for rank,r in enumerate(seed,1):
            r['initial_rank']=rank;r['initial_score']=round(120-(rank-1)*100/max(1,n-1))
            r['question_sha256']=question_snapshot(c,r['question_id'])['sha256']
    result={'format':'pdr-hardest-video-selection/1','ordered_sources':list(VIDEOS),'count':n,
        'score_formula':'round(120 - (rank - 1) * 100 / (N - 1)); N is verified unique count; N=100 gives denominator 99',
        'score_is_real_error_count':False,'timestamp_precision':'видимий кадр з кроком 30 с, не точний початок репліки; інтервал появи збережено',
        'records':seed}
    write(OUT/'verified-selection.json',result);write(OUT/'verified-occurrences.json',rows)
    write(OUT/'manual-review.json',manual)
    lines=['# Перевірене зіставлення двох відео','',f'Підтверджено {n} унікальних запитань, {len(rows)} появ; для ручної перевірки — {len(manual)} появ.',
        '','Порядок: перша поява у першому джерелі, потім нові запитання другого. Номери в кадрі не приймалися за source_key. Бали — початкова редакторська оцінка, а не помилки.',
        '', 'Час посилання — фактично перевірений кадр; точність появи поки обмежена 30-секундним інтервалом. Це не заявка на перевірене відеопояснення правильного ключа.',
        '', '| Позиція | Номер банку | Відео | Перевірений час, с | Початковий бал |','|---:|---|---|---:|---:|']
    lines += [f"| {r['initial_rank']} | {r['source_key']} | {r['youtube_id']} | {r['start_seconds']} | {r['initial_score']} |" for r in seed]
    lines+=['','## Неоднозначні відповідності','']+[f"- {r['youtube_id']} · {r['seconds']} с · {r['candidate']}: {r['reason']}" for r in manual]
    (OUT/'MATCHING-REPORT.md').write_text('\n'.join(lines)+'\n',encoding='utf8')
    print(json.dumps({'unique':n,'occurrences':len(rows),'manual':len(manual),'duplicates_removed':len(rows)-n}))

if __name__=='__main__':build()
