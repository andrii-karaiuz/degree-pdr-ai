"""Chrome UI checks with read-only bank counts and intercepted HTTP responses.

No HTTP request reaches the backend. Exam attempts and preferences are synthetic;
only public topic counts are read from PostgreSQL in a read-only transaction.
"""
import json,sys
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlparse
from playwright.sync_api import sync_playwright,expect

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'database/scripts'))
from local_postgres import ProjectPostgres
from backend.app.config import Settings
from backend.app.repository import PostgresRepository

BASE='http://127.0.0.1:5191'
OUT=ROOT/'database/generated/compact-home-exam/20261118'
ALL=['A','A1','B','B1','BE','C','C1','CE','C1E','D','D1','DE','D1E','T']


def main():
    OUT.mkdir(parents=True,exist_ok=True)
    class ReadPool:
        @contextmanager
        def connection(self):yield conn
    with ProjectPostgres().connect() as conn,conn.transaction():
        conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        repo=PostgresRepository(ReadPool(),Settings().edition)
        bank_topics={'all':repo.topics(ALL),'B':repo.topics(['B'])}
    report={'passed':False,'widths':[320,390,1440],'counts':{},'results':[],
            'page_errors':[],'unexpected_requests':[],'database_writes':0}
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe',headless=True)
        for scope,topics in bank_topics.items():
            for passed in [False,True]:
                correct,wrong,unanswered=(18,2,0) if passed else (2,0,18)
                attempt={'id':'synthetic-ui-exam','mode':'exam','run_type':'standard','category_codes':['B'],
                    'selection_filter':'all','started_at':'2026-11-18T00:00:00Z','finished_at':'2026-11-18T00:01:00Z',
                    'questions':[{'id':i,'topic_id':1,'source_key':f'99:{i}','body':f'Synthetic UI exam {i}',
                        'options':[{'ordinal':1,'body':'Synthetic A'},{'ordinal':2,'body':'Synthetic B'}],'images':[]} for i in range(1,21)],
                    'answers':[], 'exam':{'run_id':'synthetic-ui-exam','category_code':'B','status':'passed' if passed else 'failed',
                        'finish_reason':'completed' if passed else 'voluntary','correct_count':correct,'incorrect_count':wrong,
                        'unanswered_count':unanswered,'elapsed_seconds':60,'remaining_seconds':0,
                        'deadline_at':'2026-11-18T00:20:00Z','server_now':'2026-11-18T00:01:00Z'}}
                original=json.dumps(attempt,sort_keys=True)
                history=[{**attempt['exam'],'run_id':attempt['id'],'started_at':attempt['started_at']}]
                context=browser.new_context(viewport={'width':390,'height':900})
                context.add_init_script("sessionStorage.setItem('pdr:splash:seen','1');localStorage.setItem('pdr:exam:last:v1','synthetic-ui-exam')")
                def respond(route):
                    path=urlparse(route.request.url).path
                    data={
                        '/api/session':{'csrf_token':'synthetic-ui-token'},
                        '/api/me/preferences':{'categories':ALL if scope=='all' else ['B'],'question_count':'20',
                            'auto_advance':False,'sound_enabled':False,'color_scheme':'light','text_size':'standard',
                            'revision':1,'initialized':True},
                        '/api/me/topics':topics,'/api/exams/current':None,'/api/exams/history':history,
                        '/api/exams/synthetic-ui-exam':attempt,
                        '/api/exams/options':{'categories':[],'notice':'Synthetic exam configuration'},
                    }
                    if route.request.method!='GET' or path not in data:
                        report['unexpected_requests'].append({'method':route.request.method,'path':path});route.abort();return
                    route.fulfill(status=200,content_type='application/json',body=json.dumps(data[path],ensure_ascii=False))
                context.route('**/api/**',respond)
                page=context.new_page();page.on('pageerror',lambda e:report['page_errors'].append(str(e)))
                page.goto(BASE);expected_total=sum(t['question_count'] for t in topics)
                counter=page.locator('.format-row.available .feature-count')
                expect(counter).to_contain_text(str(len(topics)))
                # Check actual category-scoped values, independent of typography.
                actual=counter.inner_text().replace('\u00a0',' ')
                assert f'{expected_total:,}'.replace(',',' ') in actual,actual
                report['counts'][scope]={'topics':len(topics),'questions':expected_total,'label':actual}
                for width in report['widths']:
                    page.set_viewport_size({'width':width,'height':900})
                    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth'),(scope,width)
                    assert counter.evaluate('(el)=>{const r=document.createRange();r.selectNodeContents(el);return r.getClientRects().length===1}')
                    page.screenshot(path=str(OUT/f'home-{scope}-{width}.png'))
                page.get_by_role('button',name='Іспит',exact=True).click()
                heading='Іспит складено' if passed else 'Іспит не складено'
                expect(page.get_by_role('heading',name=heading,exact=True)).to_be_visible()
                expect(page.get_by_label('Результат у відсотках')).to_contain_text('90%' if passed else '10%')
                assert page.get_by_text('РЕЗУЛЬТАТ ТРЕНУВАЛЬНОГО ІСПИТУ',exact=True).count()==0
                assert page.locator('.exam-result-screen > .lead').count()==0
                assert not page.get_by_text('Категорія B · Іспит завершено достроково',exact=True).count()
                for width in report['widths']:
                    page.set_viewport_size({'width':width,'height':900})
                    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth'),(passed,width)
                    page.screenshot(path=str(OUT/f'exam-{passed}-{width}.png'))
                page.get_by_role('button',name='Новий іспит',exact=True).click()
                expect(page.get_by_role('heading',name='Історія іспитів',exact=True)).to_be_visible()
                expect(page.locator('.exam-history .topic-row strong')).to_contain_text('Складено' if passed else 'Не складено')
                assert json.dumps(attempt,sort_keys=True)==original
                assert history[0]['finish_reason']==('completed' if passed else 'voluntary')
                report['results'].append({'scope':scope,'status':attempt['exam']['status'],'reason_preserved':True})
                context.close()
        report['chrome']=browser.version;browser.close()
    assert not report['page_errors'] and not report['unexpected_requests'],report
    report['passed']=True
    (OUT/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps(report,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
