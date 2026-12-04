import { StrictMode } from 'react';
import { fireEvent,render,screen } from '@testing-library/react';
import { beforeEach,describe,expect,it,vi } from 'vitest';
import App from '../App';
import { DEFAULT_PREFERENCES } from '../preferences';
import { questionFromHash,questionLink } from '../questionLinks';
import type { CategoryCode,ServerRun } from '../types';

vi.mock('../hooks/useQuizBackGuard',()=>({useQuizBackGuard:()=>()=>Promise.resolve()}));
const question={id:1359,source_key:'33:293',topic_id:33,body:'Synthetic normal question?',options:[1,2,3,4,5].map(ordinal=>({ordinal,body:`Synthetic option ${ordinal}`})),images:[]};
const item={id:1359,source_key:'33:293',excerpt:question.body,topic_id:33,topic_code:'33',topic_title:'Synthetic topic',attempt_count:0,mistake_count:0,latest_correct:null,bookmarked:false,matched_in_options:false};
const foreign=['43:34','51:35','55:4','55:24','56:17'];
const ok=(data:unknown,status=200)=>Promise.resolve({ok:status===200,status,json:async()=>data} as Response);
let categories:CategoryCode[];let blocked=false;let initialized=true;
beforeEach(()=>{
 history.replaceState({},'','/');localStorage.clear();sessionStorage.clear();sessionStorage.setItem('pdr:splash:seen','1');categories=['B'];blocked=false;initialized=true;
 vi.stubGlobal('matchMedia',vi.fn(()=>({matches:false,addEventListener:vi.fn(),removeEventListener:vi.fn()})));
 let run:ServerRun;
 vi.stubGlobal('fetch',vi.fn((url:string,init?:RequestInit)=>{
  const u=new URL(url,'http://localhost');
  if(u.pathname==='/api/session')return ok({csrf_token:'synthetic'});
  if(u.pathname==='/api/me/preferences'){if(init?.method==='PATCH')throw Error('Search must not change preferences');return ok({...DEFAULT_PREFERENCES,categories,initialized,revision:1});}
  if(u.pathname==='/api/me/topics')return ok([]);
  if(u.pathname==='/api/search/questions'){
   const key=(u.searchParams.get('q')||'').replace(/\s*[:.]\s*|\s+/g,':');const own=key==='33:293';const excluded=foreign.includes(key)?'category':own&&u.searchParams.get('selection_filter')==='saved'?'history':null;
   return ok({items:own&&!excluded?[item]:[],total:own&&!excluded?1:0,page:1,page_size:20,total_pages:own&&!excluded?1:0,ranking_method:'synthetic',exact_identifier:key,excluded_by:excluded});
  }
  if(u.pathname==='/api/runs'){
   if(blocked)return ok({detail:'Завершіть іспит перед початком навчального тесту'},409);
   run={id:crypto.randomUUID(),run_type:'search',mode:'practice',category_codes:['B'],selection_filter:'all',started_at:new Date().toISOString(),finished_at:null,questions:[question],question_ids:[1359],answers:[]};return ok(run);
  }
  if(u.pathname==='/api/answers'){
   const body=JSON.parse(init!.body as string);const result={...body,is_correct:true,correct_ordinal:5,correct_answer:question.options[4],history_saved:true};run.answers.push(result);return ok(result);
  }
  if(u.pathname.endsWith('/explanation'))return ok({status:'ready',rules:[{block_id:11,point_code:'3.34',body:'Synthetic normative text.',section_number:33,locator:'synthetic',application_text:'Synthetic explanation after answering.',edition_date:'2026-10-14'}]});
  throw Error('Unexpected URL '+url);
 }));
});
const calls=(path:string)=>vi.mocked(fetch).mock.calls.filter(([url])=>new URL(String(url),'http://localhost').pathname===path);
async function search(query:string){render(<App/>);fireEvent.click(screen.getByRole('button',{name:'Пошук запитань'}));fireEvent.change(screen.getByRole('textbox',{name:'Пошук запитань'}),{target:{value:query}});}

describe('Category-scoped normal question search',()=>{
 it.each(['33:293','33.293','33 293','33: 293','33. 293'])('opens a normal unanswered test for %s and reveals feedback only after answering',async query=>{
  await search(query);fireEvent.click(await screen.findByRole('button',{name:/Запитання 33:293 Synthetic/}));
  await screen.findByRole('heading',{name:question.body});expect(screen.getByRole('button',{name:/Synthetic option 5/})).toBeEnabled();
  expect(screen.queryByText('Правильно! Так тримати.')).not.toBeInTheDocument();expect(screen.queryByRole('region',{name:'Пояснення'})).not.toBeInTheDocument();
  expect(calls('/api/answers')).toHaveLength(0);expect(vi.mocked(fetch).mock.calls.some(([url])=>String(url).includes('question-review'))).toBe(false);
  fireEvent.click(screen.getByRole('button',{name:/Synthetic option 5/}));await screen.findByText('Правильно! Так тримати.');fireEvent.click(screen.getByRole('button',{name:'Пояснення'}));await screen.findByText('Synthetic explanation after answering.');expect(calls('/api/answers')).toHaveLength(1);
 });
 it.each(foreign)('shows only a category message for %s under B',async key=>{
  await search(key);await screen.findByText(new RegExp(`Запитання ${key} не належить`));expect(document.querySelectorAll('.search-result-row')).toHaveLength(0);expect(calls('/api/runs')).toHaveLength(0);
  expect(screen.queryByText('Ключ PostgreSQL:')).not.toBeInTheDocument();expect(screen.queryByRole('button',{name:'Скинути фільтри пошуку'})).not.toBeInTheDocument();
  expect(new URL(String(calls('/api/search/questions').at(-1)![0]),'http://localhost').searchParams.getAll('categories')).toEqual(['B']);
 });
 it('preserves a history filter and provides an explanation rather than expanding it',async()=>{
  await search('33:293');fireEvent.change(screen.getByRole('combobox',{name:'Фільтр пошуку'}),{target:{value:'saved'}});
  await screen.findByText(/виключено поточним фільтром історії/);expect(screen.getByRole('combobox',{name:'Фільтр пошуку'})).toHaveValue('saved');expect(document.querySelectorAll('.search-result-row')).toHaveLength(0);expect(calls('/api/runs')).toHaveLength(0);
 });
 it('opens a direct URL and a fresh mount as unanswered normal questions, including StrictMode',async()=>{
  history.replaceState({},'',questionLink('33:293'));localStorage.setItem('pdr:categories:v1','["A"]');initialized=false;
  const app=render(<StrictMode><App/></StrictMode>);await screen.findByRole('heading',{name:question.body});expect(calls('/api/runs')).toHaveLength(1);expect(calls('/api/answers')).toHaveLength(0);
  expect(localStorage.getItem('pdr:categories:v1')).toBe('["A"]');expect(screen.queryByText('Збережена правильна відповідь')).not.toBeInTheDocument();
  app.unmount();render(<App/>);await screen.findByRole('heading',{name:question.body});expect(calls('/api/runs')).toHaveLength(2);expect(calls('/api/answers')).toHaveLength(0);
 });
 it('does not open a direct foreign-category URL or change B preferences',async()=>{
  history.replaceState({},'',questionLink('43:34'));render(<App/>);await screen.findByText(/Запитання 43:34 не належить/);expect(calls('/api/runs')).toHaveLength(0);expect(categories).toEqual(['B']);
 });
 it('requires a selected category instead of searching all categories',async()=>{
  categories=[];await search('33:293');await screen.findByRole('button',{name:'Кабінет → Категорії'});expect(calls('/api/search/questions')).toHaveLength(0);expect(calls('/api/runs')).toHaveLength(0);
 });
 it('respects the backend exam guard for direct links and never shows a key',async()=>{
  blocked=true;history.replaceState({},'',questionLink('33:293'));render(<App/>);expect(await screen.findByRole('alert')).toHaveTextContent('Завершіть іспит перед початком навчального тесту');
  expect(screen.queryByRole('heading',{name:question.body})).not.toBeInTheDocument();expect(calls('/api/answers')).toHaveLength(0);expect(screen.queryByText('Ключ PostgreSQL:')).not.toBeInTheDocument();
 });
 it('preserves identifiers in links and rejects malformed encoding without exposing keys',()=>{
  expect(questionFromHash(questionLink('16.2:1'))).toBe('16.2:1');expect(questionFromHash('#question/%')).toBe('');expect(questionFromHash('#theory')).toBeNull();
 });
});
