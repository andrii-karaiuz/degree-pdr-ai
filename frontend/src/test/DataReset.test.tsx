import {fireEvent,render,screen,waitFor,within} from '@testing-library/react';
import {beforeEach,describe,expect,it,vi} from 'vitest';
import App from '../App';
import {DEFAULT_PREFERENCES} from '../preferences';
import type {ResetScope} from '../preferences';

// Browser transport fixtures only: these tests cannot reach PostgreSQL.
const labels:Record<ResetScope,string>={tests:'Обнулити статистику тестів',bookmarks:'Обнулити збережені запитання',exams:'Обнулити історію іспитів',all:'Скинути все до початкового стану'};
let profile:typeof DEFAULT_PREFERENCES,practice:number[],exams:number[],bookmarks:number,active:boolean,failed:boolean;
const ok=(data:unknown)=>Promise.resolve({ok:true,status:200,json:async()=>data} as Response);
function stats(){const correct=practice.filter(Boolean).length+exams.filter(Boolean).length;return {answered_unique:practice.length+exams.length,correct_unique:correct,correct_answers:correct,incorrect_answers:practice.filter(x=>!x).length+exams.filter(x=>!x).length,bookmarked:bookmarks,completed_exams:exams.length?1:0};}
beforeEach(()=>{
 history.replaceState({},'','/');localStorage.clear();sessionStorage.setItem('pdr:splash:seen','1');
 profile={...DEFAULT_PREFERENCES,categories:['B'],question_count:'10',color_scheme:'dark',text_size:'large',auto_advance:true,sound_enabled:true,revision:5,initialized:true};practice=[1,0,0];exams=[1,0];bookmarks=2;active=false;failed=false;
 vi.stubGlobal('fetch',vi.fn((url:string,init?:RequestInit)=>{
  const u=new URL(url,'http://localhost');
  if(u.pathname==='/api/account/leaderboard')return ok({items:[]});
  if(u.pathname==='/api/session')return ok({csrf_token:'synthetic-csrf'});
  if(u.pathname==='/api/me/preferences')return ok(profile);
  if(u.pathname==='/api/me/topics')return ok([]);
  if(u.pathname==='/api/me/statistics')return ok({overall:stats(),selected_categories:profile.categories,selected:null});
  if(u.pathname==='/api/me/progress/reset-status')return ok({active_sessions:active?[{id:'fresh-fixture',mode:'exam',run_type:'standard',answers:0}]:[],preview:{}});
  if(u.pathname==='/api/runs/fresh-fixture/finish'){active=false;return ok({finished:true});}
  if(u.pathname==='/api/me/progress/prepare'){
   const body=JSON.parse(init!.body as string);const scope=body.scope||body.scopes.join('+');
   return ok({confirmation_token:'a'.repeat(43),scope,expires_at:new Date(Date.now()+300000).toISOString(),preview:{answers:5,questions:5,test_answers:3,exam_answers:2,training_sessions:3,exam_sessions:1,bookmarks:2,theory_bookmarks:1,reading_progress:1},preserved:[]});
  }
  if(u.pathname==='/api/me/progress/clear'){
   if(failed)return Promise.resolve({ok:false,status:503,json:async()=>({})} as Response);
   const body=JSON.parse(init!.body as string);const scope=body.scope||body.scopes.join('+');
   if(scope==='all'||scope.split('+').includes('tests'))practice=[];
   if(scope==='all'||scope.split('+').includes('exams'))exams=[];
   if(scope==='all'||scope.split('+').includes('bookmarks'))bookmarks=0;
   if(scope==='all')profile={...DEFAULT_PREFERENCES,categories:[],initialized:true,revision:6};
   return ok({cleared:true,scope,preferences:profile,removed:{},preserved:[]});
  }
  throw Error(`Unexpected fixture request ${url}`);
 }));
});
async function open(){render(<App/>);fireEvent.click(screen.getByRole('button',{name:'Кабінет'}));fireEvent.click(await screen.findByRole('button',{name:'Налаштування'}));await waitFor(()=>expect(screen.getByRole('button',{name:/^Обнулити дані/})).toBeEnabled());}
async function selection(){fireEvent.click(screen.getByRole('button',{name:/^Обнулити дані/}));}
async function prepare(scope:ResetScope){await selection();if(scope==='all')fireEvent.click(screen.getByRole('button',{name:labels.all}));else{fireEvent.click(screen.getByRole('checkbox',{name:labels[scope]}));fireEvent.click(screen.getByRole('button',{name:'Обнулити вибране'}));}await waitFor(()=>expect(within(screen.getByRole('dialog')).getByRole('button',{name:scope==='all'?'Перейти до підтвердження':'Підтвердити скидання'})).toBeEnabled());}
function field(label:string){return screen.getByText(label,{selector:'dt'}).parentElement!.querySelector('dd');}
const clears=()=>vi.mocked(fetch).mock.calls.filter(([url])=>url==='/api/me/progress/clear');

describe('Four scoped personal data resets',()=>{
 it('shows one compact entry with three independent checkboxes and a separate full action',async()=>{
  await open();expect(document.querySelectorAll('.settings-reset-row')).toHaveLength(0);await selection();
  for(const scope of ['tests','bookmarks','exams'] as ResetScope[])expect(screen.getByRole('checkbox',{name:labels[scope]})).toBeVisible();
  expect(screen.getByRole('button',{name:labels.all})).toBeVisible();expect(screen.getByRole('button',{name:'Обнулити вибране'})).toBeDisabled();
 });
 it.each(['tests','bookmarks','exams','all'] as ResetScope[])('cancelling %s never requests deletion',async scope=>{
  await open();await prepare(scope);fireEvent.click(within(screen.getByRole('dialog')).getByRole('button',{name:'Скасувати'}));
  expect(clears()).toHaveLength(0);expect(field('Унікальних правильно розв’язаних')).toHaveTextContent('2');expect(bookmarks).toBe(2);
 });
 it.each(['tests','bookmarks','exams'] as ResetScope[])('confirms only %s and refreshes real response counters without a reload',async scope=>{
  await open();await prepare(scope);expect(clears()).toHaveLength(0);
  fireEvent.click(within(screen.getByRole('dialog')).getByRole('button',{name:'Підтвердити скидання'}));
  await waitFor(()=>expect(clears()).toHaveLength(1));
  expect(JSON.parse(clears()[0][1]!.body as string)).toMatchObject({scope,confirmation_token:'a'.repeat(43),confirmation_text:'ОЧИСТИТИ'});
  expect(clears()[0][1]?.headers).toMatchObject({'X-CSRF-Token':'synthetic-csrf'});
  await waitFor(()=>expect(field('Унікальних правильно розв’язаних')).toHaveTextContent(scope==='bookmarks'?'2':'1'));
  expect(bookmarks).toBe(scope==='bookmarks'?0:2);expect(screen.queryByText('У закладках',{exact:true})).toBeNull();
  expect(field('Завершених іспитів')).toHaveTextContent(scope==='exams'?'0':'1');
  expect(screen.getByRole('combobox',{name:'Тема оформлення'})).toHaveValue('dark');
 });
 it('requires the second confirmation and exact phrase for all, then clears stale device caches and accepts defaults immediately',async()=>{
  await open();localStorage.setItem('pdr:exam:last:v1','old-fixture');
  await prepare('all');fireEvent.click(within(screen.getByRole('dialog')).getByRole('button',{name:'Перейти до підтвердження'}));
  const button=within(screen.getByRole('dialog')).getByRole('button',{name:'Підтвердити скидання'});
  expect(button).toBeDisabled();expect(clears()).toHaveLength(0);
  fireEvent.change(screen.getByRole('textbox',{name:'Підтвердження очищення'}),{target:{value:'очистити'}});expect(button).toBeDisabled();
  fireEvent.change(screen.getByRole('textbox',{name:'Підтвердження очищення'}),{target:{value:'ОЧИСТИТИ'}});fireEvent.click(button);
  await waitFor(()=>expect(field('Унікальних правильно розв’язаних')).toHaveTextContent('0'));
  expect(bookmarks).toBe(0);expect(field('Завершених іспитів')).toHaveTextContent('0');
  expect(screen.getByRole('combobox',{name:'Стандартна кількість запитань'})).toHaveValue('20');expect(screen.getByRole('combobox',{name:'Тема оформлення'})).toHaveValue('system');
  expect(screen.getByRole('combobox',{name:'Розмір тексту застосунку'})).toHaveValue('standard');expect(profile.categories).toEqual([]);
  expect(localStorage.getItem('pdr:categories:v1')).toBe('[]');expect(localStorage.getItem('pdr:exam:last:v1')).toBeNull();
  expect(document.querySelector('.settings-success')).toHaveTextContent('Ваш профіль збережено');
 });
 it('cancels the final all confirmation without clearing',async()=>{
  await open();await prepare('all');fireEvent.click(within(screen.getByRole('dialog')).getByRole('button',{name:'Перейти до підтвердження'}));
  fireEvent.change(screen.getByRole('textbox',{name:'Підтвердження очищення'}),{target:{value:'ОЧИСТИТИ'}});fireEvent.click(within(screen.getByRole('dialog')).getByRole('button',{name:'Скасувати'}));expect(clears()).toHaveLength(0);
 });
 it('blocks resets for a server-owned active session until explicitly finished',async()=>{
  active=true;render(<App/>);fireEvent.click(screen.getByRole('button',{name:'Кабінет'}));fireEvent.click(await screen.findByRole('button',{name:'Налаштування'}));await screen.findByText(/Спочатку завершіть або скасуйте активні тести/);
  expect(screen.getByRole('button',{name:/^Обнулити дані/})).toBeDisabled();
  fireEvent.click(screen.getByRole('button',{name:'Завершити активні сесії'}));fireEvent.click(within(screen.getByRole('dialog')).getByRole('button',{name:'Скасувати'}));expect(active).toBe(true);
  fireEvent.click(screen.getByRole('button',{name:'Завершити активні сесії'}));fireEvent.click(within(screen.getByRole('dialog')).getByRole('button',{name:'Завершити сесії'}));
  await waitFor(()=>expect(screen.getByRole('button',{name:/^Обнулити дані/})).toBeEnabled());expect(clears()).toHaveLength(0);
 });
 it('keeps visible history and the confirmation when deletion fails',async()=>{
  failed=true;await open();await prepare('tests');fireEvent.click(within(screen.getByRole('dialog')).getByRole('button',{name:'Підтвердити скидання'}));
  await screen.findByRole('alert');expect(field('Унікальних правильно розв’язаних')).toHaveTextContent('2');expect(screen.getByRole('dialog')).toBeVisible();expect(practice).toHaveLength(3);
 });
 it('combines tests and bookmarks into one confirmation token and one atomic request',async()=>{
  await open();await selection();fireEvent.click(screen.getByRole('checkbox',{name:labels.tests}));fireEvent.click(screen.getByRole('checkbox',{name:labels.bookmarks}));
  fireEvent.click(screen.getByRole('button',{name:'Обнулити вибране'}));await waitFor(()=>expect(screen.getByRole('button',{name:'Підтвердити скидання'})).toBeEnabled());
  fireEvent.click(screen.getByRole('button',{name:'Підтвердити скидання'}));await waitFor(()=>expect(bookmarks).toBe(0));
  expect(clears()).toHaveLength(1);expect(JSON.parse(clears()[0][1]!.body as string)).toMatchObject({scopes:['tests','bookmarks']});expect(field('Завершених іспитів')).toHaveTextContent('1');
 });
});
