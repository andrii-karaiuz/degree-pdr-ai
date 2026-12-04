import { act,fireEvent,render,screen,waitFor,within } from '@testing-library/react';
import { beforeEach,describe,expect,it,vi } from 'vitest';
import App from '../App';
import { DEFAULT_PREFERENCES } from '../preferences';
import { CATEGORY_CODES } from '../types';
import type { AnswerResult,Question,ServerRun } from '../types';
import { Quiz } from '../components/Quiz';

// Synthetic transport fixtures only. No real PostgreSQL cleanup is called.
const questions:Question[]=Array.from({length:26},(_,n)=>({id:n+1,topic_id:7,source_key:`99:${n+1}`,body:`Synthetic search question ${n+1}`,options:[{ordinal:1,body:'Synthetic A'},{ordinal:2,body:'Synthetic B'}],images:[]}));
let preferences={...DEFAULT_PREFERENCES,categories:['B'] as typeof DEFAULT_PREFERENCES.categories,initialized:true,revision:1};
let submissions=0;let bookmarks=new Set<number>();
const ok=(data:unknown)=>Promise.resolve({ok:true,status:200,json:()=>Promise.resolve(data)} as Response);
beforeEach(()=>{
 history.replaceState({},'','/');localStorage.clear();sessionStorage.setItem('pdr:splash:seen','1');preferences={...DEFAULT_PREFERENCES,categories:['B'],initialized:true,revision:1};submissions=0;bookmarks=new Set();
 const runs=new Map<string,ServerRun>();
 vi.stubGlobal('matchMedia',vi.fn(()=>({matches:true,addEventListener:vi.fn(),removeEventListener:vi.fn()})));
 vi.stubGlobal('fetch',vi.fn((url:string,init?:RequestInit)=>{
  const u=new URL(url,'http://localhost');
  if(u.pathname==='/api/account/leaderboard')return ok({items:[]});
  if(u.pathname==='/api/session')return ok({csrf_token:'synthetic-csrf'});
  if(u.pathname==='/api/me/preferences'){
   if(init?.method==='PATCH')preferences={...preferences,...JSON.parse(init.body as string),initialized:true,revision:preferences.revision+1};
   return ok(preferences);
  }
  if(u.pathname==='/api/me/preferences/reset'){preferences={...DEFAULT_PREFERENCES,initialized:true,revision:preferences.revision+1};return ok(preferences);}
  if(u.pathname==='/api/me/statistics')return ok({overall:{answered_unique:0,correct_answers:0,incorrect_answers:0,bookmarked:bookmarks.size,completed_exams:0},selected_categories:preferences.categories,selected:preferences.categories.length?{total_questions:26,answered_unique:0,progress_percent:0,correct_answers:0,incorrect_answers:0,bookmarked:bookmarks.size,completed_exams:0}:null});
  if(u.pathname==='/api/me/progress/reset-status')return ok({active_sessions:[],preview:{}});
  if(u.pathname==='/api/me/topics')return ok([{id:7,code:'99',title:'Synthetic topic',question_count:26,filter_counts:{all:26,new:26,correct:0,mistakes:0,saved:0}}]);
  if(u.pathname==='/api/categories')return ok(CATEGORY_CODES.map(code=>({code,topic_count:1,question_count:26})));
  if(u.pathname==='/api/search/questions'){
   const page=Number(u.searchParams.get('page')||1);return ok({items:questions.slice((page-1)*20,page*20).map(q=>({id:q.id,source_key:q.source_key,excerpt:q.body,topic_id:7,topic_code:'99',topic_title:'Synthetic topic',attempt_count:0,mistake_count:0,latest_correct:null,bookmarked:bookmarks.has(q.id),matched_in_options:false})),total:26,page,page_size:20,total_pages:2,ranking_method:'synthetic transport fixture'});
  }
  if(u.pathname==='/api/runs'){
   const data=JSON.parse(init!.body as string);const chosen=data.focus_question_id?questions.filter(q=>q.id===data.focus_question_id):questions.slice(0,data.size);
   const run:ServerRun={id:crypto.randomUUID(),run_type:data.run_type,session_type:data.run_type,mode:'practice',category_codes:data.categories,selection_filter:data.selection_filter,started_at:new Date().toISOString(),finished_at:null,questions:chosen,question_ids:chosen.map(q=>q.id),question_count:chosen.length,answers:[]};runs.set(run.id,run);return ok({...run,questions:chosen.slice(0,20)});
  }
  if(u.pathname.startsWith('/api/runs/')){
   const run=runs.get(u.pathname.split('/')[3])!;if(u.pathname.endsWith('/finish')){run.finished_at=new Date().toISOString();return ok({finished:true});}
   const page=Number(u.searchParams.get('page')||1);return ok({...run,questions:run.questions.slice((page-1)*20,page*20)});
  }
  if(u.pathname==='/api/answers'){
   const data=JSON.parse(init!.body as string);submissions++;const answer:AnswerResult={...data,is_correct:true,correct_ordinal:1,correct_answer:{ordinal:1,body:'Synthetic A'},history_saved:true};runs.get(data.run_id)!.answers.push(answer);return ok(answer);
  }
  if(u.pathname.startsWith('/api/bookmarks/')){const id=Number(u.pathname.split('/').pop());if(init?.method==='PUT')bookmarks.add(id);else bookmarks.delete(id);return ok({bookmarked:bookmarks.has(id)});}
  if(u.pathname==='/api/me/progress/prepare')return ok({confirmation_token:'a'.repeat(43),scope:JSON.parse(init!.body as string).scope,expires_at:new Date(Date.now()+300000).toISOString(),preview:{answers:0,questions:0,training_sessions:0,exam_sessions:0,bookmarks:0,theory_bookmarks:0},preserved:[]});
  if(u.pathname==='/api/me/progress/clear')return ok({cleared:true,scope:JSON.parse(init!.body as string).scope,preferences});
  throw Error(`Unexpected synthetic fixture request ${url}`);
 }));
});
const openSearch=async()=>{render(<App/>);fireEvent.click(screen.getByRole('button',{name:'Пошук запитань'}));await screen.findByText('Знайдено запитань:');};
describe('Search and profile settings',()=>{
 it('paginates search on the server and preserves query/filter after a focused training',async()=>{
  await openSearch();expect(document.querySelectorAll('.search-result-row')).toHaveLength(20);expect(document.querySelector('.format-list')).not.toBeInTheDocument();
  fireEvent.change(screen.getByRole('textbox',{name:'Пошук запитань'}),{target:{value:'тестова фраза'}});expect(screen.queryByRole('combobox',{name:'Спосіб пошуку'})).not.toBeInTheDocument();expect(screen.queryByRole('combobox',{name:'Сортування пошуку'})).not.toBeInTheDocument();expect(screen.queryByText('Фільтри',{exact:true})).not.toBeInTheDocument();fireEvent.change(screen.getByRole('combobox',{name:'Фільтр пошуку'}),{target:{value:'saved'}});
  await screen.findByText('Знайдено запитань:');
  fireEvent.click(screen.getByRole('button',{name:'Запитання 99:1 Synthetic search question 1'}));await screen.findByRole('heading',{name:'Synthetic search question 1'});
  const call=vi.mocked(fetch).mock.calls.find(([u])=>u==='/api/runs')!;expect(JSON.parse(call[1]!.body as string)).toMatchObject({run_type:'search',focus_question_id:1,search_query:'тестова фраза',search_match:'words',search_sort:'relevance',selection_filter:'saved',size:1});
  fireEvent.click(screen.getByRole('button',{name:/Synthetic A/}));await screen.findByText('Правильно! Так тримати.');fireEvent.click(screen.getByRole('button',{name:'Зберегти запитання'}));await screen.findByRole('button',{name:'Прибрати зі збережених'});
  fireEvent.click(screen.getByRole('button',{name:'Далі'}));await screen.findByRole('heading',{name:'Тест завершено'});fireEvent.click(screen.getByRole('button',{name:'Назад'}));await screen.findByRole('heading',{name:'Пошук запитань'});
  expect(screen.getByRole('textbox',{name:'Пошук запитань'})).toHaveValue('тестова фраза');expect(screen.getByRole('combobox',{name:'Фільтр пошуку'})).toHaveValue('saved');expect(submissions).toBe(1);
 });
 it('trains all found IDs with the shared carousel while loading only twenty question bodies initially',async()=>{
  await openSearch();fireEvent.click(document.querySelector('.search-quantity-settings summary')!);fireEvent.click(screen.getByRole('button',{name:'Усі'}));fireEvent.click(screen.getByRole('button',{name:'ТРЕНУВАТИ ДОБІРКУ'}));await screen.findByRole('heading',{name:'Synthetic search question 1'});
  fireEvent.click(screen.getByRole('button',{name:/Synthetic A/}));await screen.findByText('Правильно! Так тримати.');
  fireEvent.click(screen.getByRole('button',{name:'Перейти до запитання 26'}));await screen.findByRole('heading',{name:'Synthetic search question 26'});
  expect(vi.mocked(fetch).mock.calls.some(([url])=>String(url).includes('page=2&page_size=20'))).toBe(true);
  fireEvent.click(screen.getByRole('button',{name:'Перейти до запитання 1'}));expect(screen.getByRole('button',{name:/Synthetic A/})).toBeDisabled();expect(submissions).toBe(1);
  fireEvent.click(screen.getByRole('button',{name:'Назад'}));fireEvent.click(screen.getByRole('button',{name:'Вийти'}));await screen.findByRole('heading',{name:'Пошук запитань'});
 });
 it('saves appearance and defaults on the server and restores them after remount despite stale local categories',async()=>{
  const app=render(<App/>);fireEvent.click(screen.getByRole('button',{name:'Кабінет'}));fireEvent.click(await screen.findByRole('button',{name:'Налаштування'}));await screen.findByRole('combobox',{name:'Тема оформлення'});
  fireEvent.change(screen.getByRole('combobox',{name:'Тема оформлення'}),{target:{value:'dark'}});await waitFor(()=>expect(document.documentElement.dataset.theme).toBe('dark'));
  fireEvent.change(screen.getByRole('combobox',{name:'Розмір тексту застосунку'}),{target:{value:'large'}});await waitFor(()=>expect(document.documentElement.dataset.textSize).toBe('large'));
  fireEvent.change(screen.getByRole('combobox',{name:'Стандартна кількість запитань'}),{target:{value:'10'}});await waitFor(()=>expect(preferences.question_count).toBe('10'));
  app.unmount();localStorage.setItem('pdr:categories:v1','["A"]');render(<App/>);fireEvent.click(screen.getByRole('button',{name:'Кабінет'}));fireEvent.click(await screen.findByRole('button',{name:'Налаштування'}));await screen.findByRole('combobox',{name:'Тема оформлення'});
  expect(screen.getByRole('combobox',{name:'Тема оформлення'})).toHaveValue('dark');expect(screen.getByRole('combobox',{name:'Стандартна кількість запитань'})).toHaveValue('10');expect(preferences.categories).toEqual(['B']);
  fireEvent.change(screen.getByRole('combobox',{name:'Тема оформлення'}),{target:{value:'system'}});await waitFor(()=>expect(preferences.color_scheme).toBe('system'));expect(document.documentElement.dataset.theme).toBe('dark');
 });
 it('shows all fourteen categories and preserves multiple choices on PostgreSQL-backed preferences',async()=>{
  render(<App/>);fireEvent.click(screen.getByRole('button',{name:'Кабінет'}));fireEvent.click(await screen.findByRole('button',{name:'Налаштування'}));fireEvent.click(screen.getByRole('button',{name:'Назад'}));fireEvent.click(screen.getByRole('button',{name:'Категорії'}));expect(await screen.findAllByRole('checkbox')).toHaveLength(15);
  fireEvent.click(screen.getByRole('checkbox',{name:'Категорія D'}));fireEvent.click(screen.getByRole('button',{name:'Зберегти вибір'}));await waitFor(()=>expect(preferences.categories).toEqual(['B','D']));await screen.findByRole('heading',{name:'Кабінет'});
 });
 it('restores the last saved appearance if a server write fails',async()=>{
  const original=vi.mocked(fetch).getMockImplementation()!;
  vi.mocked(fetch).mockImplementation((url,init)=>String(url)==='/api/me/preferences'&&init?.method==='PATCH'?Promise.resolve({ok:false,status:503,json:async()=>({})} as Response):original(url,init));
  render(<App/>);fireEvent.click(screen.getByRole('button',{name:'Кабінет'}));fireEvent.click(await screen.findByRole('button',{name:'Налаштування'}));const theme=await screen.findByRole('combobox',{name:'Тема оформлення'});
  expect(theme).toHaveValue('system');fireEvent.change(theme,{target:{value:'light'}});
  await waitFor(()=>expect(theme).toHaveValue('system'));expect(preferences.color_scheme).toBe('system');expect(await screen.findByRole('alert')).toHaveTextContent('тимчасово недоступний');
 });
 it('requires two confirmations and the exact phrase before the mocked clear request, and cancellation issues no clear',async()=>{
  render(<App/>);fireEvent.click(screen.getByRole('button',{name:'Кабінет'}));fireEvent.click(await screen.findByRole('button',{name:'Налаштування'}));await waitFor(()=>expect(screen.getByRole('button',{name:/^Обнулити дані/})).toBeEnabled());fireEvent.click(screen.getByRole('button',{name:/^Обнулити дані/}));fireEvent.click(screen.getByRole('button',{name:'Скинути все до початкового стану'}));
  await waitFor(()=>expect(within(screen.getByRole('dialog')).getByRole('button',{name:'Скасувати'})).toBeEnabled());let dialog=screen.getByRole('dialog');fireEvent.click(within(dialog).getByRole('button',{name:'Скасувати'}));expect(vi.mocked(fetch).mock.calls.some(([u])=>u==='/api/me/progress/clear')).toBe(false);
  fireEvent.click(screen.getByRole('button',{name:/^Обнулити дані/}));fireEvent.click(screen.getByRole('button',{name:'Скинути все до початкового стану'}));await waitFor(()=>expect(within(screen.getByRole('dialog')).getByRole('button',{name:'Перейти до підтвердження'})).toBeEnabled());fireEvent.click(within(screen.getByRole('dialog')).getByRole('button',{name:'Перейти до підтвердження'}));
  const input=await screen.findByRole('textbox',{name:'Підтвердження очищення'});dialog=screen.getByRole('dialog');expect(within(dialog).getByRole('button',{name:'Підтвердити скидання'})).toBeDisabled();
  fireEvent.change(input,{target:{value:'ОЧИСТИТИ'}});expect(vi.mocked(fetch).mock.calls.some(([u])=>u==='/api/me/progress/clear')).toBe(false);
  fireEvent.click(within(dialog).getByRole('button',{name:'Скасувати'}));expect(vi.mocked(fetch).mock.calls.some(([u])=>u==='/api/me/progress/clear')).toBe(false);
 });
 it('resets only settings after explicit confirmation and never submits a progress-clear request',async()=>{
  render(<App/>);fireEvent.click(screen.getByRole('button',{name:'Кабінет'}));fireEvent.click(await screen.findByRole('button',{name:'Налаштування'}));await waitFor(()=>expect(screen.getByRole('button',{name:'Відновити стандартні параметри'})).toBeEnabled());fireEvent.click(screen.getByRole('button',{name:'Відновити стандартні параметри'}));
  fireEvent.click(within(screen.getByRole('dialog')).getByRole('button',{name:'Відновити'}));await waitFor(()=>expect(preferences.categories).toEqual([]));
  expect(preferences.question_count).toBe('20');expect(vi.mocked(fetch).mock.calls.some(([u])=>u==='/api/me/progress/clear')).toBe(false);
 });
});
describe('Training auto advance',()=>{
 it('waits for a saved answer and cancels scheduled navigation when the exit dialog opens',async()=>{
  vi.useFakeTimers();const go=vi.fn();const answer=vi.fn(async()=>({question_id:1,selected_ordinal:1,is_correct:true,correct_ordinal:1,correct_answer:{ordinal:1,body:'Synthetic A'},history_saved:true}));
  const session={topic:{id:7,code:'99',title:'Synthetic',question_count:2},questions:questions.slice(0,2),size:2,startedAt:Date.now(),index:0,answers:{},finished:false,categories:['B'] as ['B'],runId:'synthetic',filter:'all' as const,runType:'search' as const};
  const app=render(<Quiz session={session} pending={null} error="" onAnswer={answer} onGo={go} onFinish={async()=>true} onResults={()=>{}} onLeave={()=>{}} onBookmark={()=>{}} bookmarkPending={false} autoAdvance/>);
  await act(async()=>{fireEvent.click(screen.getByRole('button',{name:/Synthetic A/}));});expect(go).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button',{name:'Назад'}));await act(async()=>vi.advanceTimersByTime(1000));expect(go).not.toHaveBeenCalled();
  app.unmount();vi.useRealTimers();
 });
});
