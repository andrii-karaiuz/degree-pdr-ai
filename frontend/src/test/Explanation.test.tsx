import {fireEvent,render,screen,waitFor} from '@testing-library/react';
import {beforeEach,describe,expect,it,vi} from 'vitest';
import App from '../App';
import {ExplanationPanel} from '../components/ExplanationPanel';
import {DEFAULT_PREFERENCES} from '../preferences';
import type {ServerRun} from '../types';

// Entirely synthetic transport data; these tests never publish normative evidence.
const rule={block_id:11,point_code:'1.10',body:'Synthetic exact normative block.',section_number:1,locator:'synthetic-locator',application_text:'Synthetic reviewed application.',edition_date:'2026-10-14'};
const question={id:1,source_key:'99:1',body:'Synthetic explanation question?',topic_id:7,options:[{ordinal:1,body:'Synthetic A'},{ordinal:2,body:'Synthetic B'}],images:[]};
const ok=(data:unknown)=>Promise.resolve({ok:true,status:200,json:async()=>data} as Response);
beforeEach(()=>{
 history.replaceState({},'','/');localStorage.clear();sessionStorage.setItem('pdr:splash:seen','1');let run:ServerRun;
 Element.prototype.scrollIntoView=vi.fn();vi.stubGlobal('IntersectionObserver',class{observe(){}disconnect(){}unobserve(){}});
 vi.stubGlobal('fetch',vi.fn((url:string,init?:RequestInit)=>{
  const u=new URL(url,'http://localhost');
  if(u.pathname==='/api/session')return ok({csrf_token:'synthetic'});
  if(u.pathname==='/api/me/preferences')return ok({...DEFAULT_PREFERENCES,categories:['B'],initialized:true,revision:1});
  if(u.pathname==='/api/me/topics')return ok([{id:7,code:'99',title:'Synthetic topic',question_count:1,filter_counts:{all:1,new:1,mistakes:0,correct:0,saved:0}}]);
  if(u.pathname==='/api/runs'){
   run={id:'synthetic-run',run_type:'standard',mode:'practice',category_codes:['B'],selection_filter:'all',started_at:new Date().toISOString(),finished_at:null,questions:[question],answers:[]};return ok(run);
  }
  if(u.pathname==='/api/answers'){
   const body=JSON.parse(init!.body as string);const answer={...body,is_correct:true,correct_ordinal:1,correct_answer:question.options[0],history_saved:true};run.answers.push(answer);return ok(answer);
  }
  if(u.pathname.endsWith('/explanation'))return ok({status:'ready',rules:[rule]});
  if(u.pathname==='/api/theory')return ok({revision:{id:1,edition_date:'2026-10-14',source_url:'https://example.invalid/',rights_note:'Synthetic only',publication_note:''},sections:[{id:1,number:1,title:'Synthetic theory',block_count:1}]});
  if(u.pathname==='/api/theory/state')return ok({bookmarks:[],progress:null,font_size:18});
  if(u.pathname==='/api/theory/videos')return ok([]);
  if(u.pathname==='/api/theory/sections/1')return ok({revision:{id:1,edition_date:'2026-10-14',source_url:'https://example.invalid/'},section:{id:1,number:1,title:'Synthetic theory',groups:[],videos:[],blocks:[{id:11,locator:rule.locator,number:'1.10',body:rule.body,kind:'clause',group_code:null,source_anchor:null,cells:null,illustrations:[]}]}});
  if(u.pathname==='/api/theory/progress')return ok({saved:true});
  throw Error('Unexpected fixture '+url);
 }));
});
const explanationCalls=()=>vi.mocked(fetch).mock.calls.filter(([u])=>String(u).endsWith('/explanation'));
describe('Reviewed question explanations',()=>{
 it('keeps ordinary explanations unlabelled and separates learner paragraphs from normative quotes',async()=>{
  const original=vi.mocked(fetch).getMockImplementation()!;
  vi.mocked(fetch).mockImplementation((url,init)=>String(url).endsWith('/explanation')?ok({status:'ready',rules:[{...rule,application_text:'First learner paragraph.\n\nSecond learner paragraph.'}]}):original(url,init));
  render(<ExplanationPanel runId="synthetic" questionId={1}/>);
  expect(await screen.findByText('First learner paragraph.')).toHaveProperty('tagName','P');
  expect(screen.getByText('Second learner paragraph.')).toHaveProperty('tagName','P');
  expect(screen.getByText(rule.body)).toHaveProperty('tagName','BLOCKQUOTE');
  expect(screen.queryByRole('complementary',{name:'Примітка автора'})).not.toBeInTheDocument();
 });
 it('renders an optional checked author note separately, without bold learner text',async()=>{
  const original=vi.mocked(fetch).getMockImplementation()!;
  const author_note={text:'Synthetic confirmed discrepancy.\n\nSecond note paragraph.',source_title:'Checked source',source_url:'https://example.org/checked'};
  vi.mocked(fetch).mockImplementation((url,init)=>String(url).endsWith('/explanation')?ok({status:'ready',rules:[rule],author_note}):original(url,init));
  render(<ExplanationPanel runId="synthetic" questionId={1}/>);
  const note=await screen.findByRole('complementary',{name:'Примітка автора'});
  expect(note).toHaveTextContent('Synthetic confirmed discrepancy.');
  expect(note.querySelectorAll('p')).toHaveLength(2);expect(note.querySelector('strong,b,blockquote')).toBeNull();
  expect(screen.getByRole('link',{name:'Checked source'})).toHaveAttribute('href',author_note.source_url);
 });
 it('does not show notes included in an unpublished payload',async()=>{
  const original=vi.mocked(fetch).getMockImplementation()!;
  vi.mocked(fetch).mockImplementation((url,init)=>String(url).endsWith('/explanation')?ok({status:'pending',rules:[],author_note:{text:'Hidden draft.'}}):original(url,init));
  render(<ExplanationPanel runId="synthetic" questionId={1}/>);await screen.findByText(/Пояснення готується/);
  expect(screen.queryByText('Hidden draft.')).not.toBeInTheDocument();
  expect(screen.queryByRole('heading',{name:'Примітка автора'})).not.toBeInTheDocument();
 });
 it('renders only selected artwork belonging to the exact displayed block with a scoped media URL',async()=>{
  vi.stubGlobal('ResizeObserver',class{observe(){}disconnect(){}});
  const artwork={id:700,block_id:11,point_code:'1.10',title:'Synthetic selected scenario',source_url:'https://example.org/image.jpg',copyright_holder:'Synthetic author',usage_permission:'Synthetic permission',permission_url:null,status:'approved',url:'/api/runs/synthetic/questions/1/explanation/illustrations/700',width:1200,height:700};
  const original=vi.mocked(fetch).getMockImplementation()!;
  vi.mocked(fetch).mockImplementation((url,init)=>String(url).endsWith('/explanation')?ok({status:'ready',rules:[rule],illustrations:[artwork,{...artwork,id:701,block_id:999,title:'Wrong block',url:'/api/runs/synthetic/questions/1/explanation/illustrations/701'}]}):original(url,init));
  render(<ExplanationPanel runId="synthetic" questionId={1}/>);
  const image=await screen.findByRole('img');expect(image).toHaveAttribute('src',artwork.url);expect(screen.getAllByRole('img')).toHaveLength(1);
  fireEvent.click(screen.getByRole('button',{name:/Збільшити: Synthetic selected/}));
  for(let n=0;n<9;n++)fireEvent.click(screen.getByRole('button',{name:'Збільшити ілюстрацію'}));
  expect(screen.getByRole('button',{name:'Скинути масштаб'})).toHaveTextContent('400%');expect(screen.getByRole('button',{name:'Збільшити ілюстрацію'})).toBeDisabled();
  expect(screen.getByRole('link',{name:'Перейти до теорії'})).toHaveAttribute('href','#theory/section/1/synthetic-locator');
 });
 it('never renders artwork supplied with an unverified explanation payload',async()=>{
  const original=vi.mocked(fetch).getMockImplementation()!;
  vi.mocked(fetch).mockImplementation((url,init)=>String(url).endsWith('/explanation')?ok({status:'pending',rules:[rule],illustrations:[{id:700,block_id:11,status:'approved',url:'/api/runs/synthetic/questions/1/explanation/illustrations/700'}]}):original(url,init));
  render(<ExplanationPanel runId="synthetic" questionId={1}/>);await screen.findByText(/Пояснення готується/);expect(screen.queryByRole('img')).not.toBeInTheDocument();expect(screen.queryByText(rule.body)).not.toBeInTheDocument();
 });
 it('shows a verified external explanation and safe source link without inventing a theory point',async()=>{
  const original=vi.mocked(fetch).getMockImplementation()!;
  const external={explanation_type:'technical',explanation_text:'Synthetic reviewed external explanation.',source_title:'Synthetic manufacturer manual',source_url:'https://example.org/manual.pdf#page=2',source_section:'Synthetic page 2',source_date:null};
  vi.mocked(fetch).mockImplementation((url,init)=>String(url).endsWith('/explanation')?ok({status:'ready',rules:[],external}):original(url,init));
  render(<ExplanationPanel runId="synthetic" questionId={1}/>);
  expect(await screen.findByText(external.explanation_text)).toBeVisible();
  const link=screen.getByRole('link',{name:'Переглянути джерело'});expect(link).toHaveAttribute('href',external.source_url);expect(link).toHaveAttribute('rel','noopener noreferrer');
  expect(screen.queryByRole('button',{name:'Перейти до теорії'})).not.toBeInTheDocument();
 });
 it.each(['javascript:alert(1)','https://password@example.org/'])('does not render an unsafe external source URL: %s',async source_url=>{
  const original=vi.mocked(fetch).getMockImplementation()!;
  vi.mocked(fetch).mockImplementation((url,init)=>String(url).endsWith('/explanation')?ok({status:'ready',rules:[],external:{explanation_text:'Synthetic external text.',source_title:'Synthetic source',source_section:'Synthetic section',source_url,source_date:null}}):original(url,init));
  render(<ExplanationPanel runId="synthetic" questionId={1}/>);await screen.findByText('Synthetic external text.');expect(screen.queryByRole('link',{name:'Переглянути джерело'})).not.toBeInTheDocument();
 });
 it('does not request an explanation until answered, then opens the exact theory block and returns to the same answered question',async()=>{
  render(<App/>);fireEvent.click(screen.getByRole('button',{name:'За темами'}));fireEvent.click(await screen.findByRole('button',{name:/Synthetic topic/}));
  fireEvent.click(screen.getByRole('button',{name:'ПОЧАТИ ТЕСТ'}));await screen.findByRole('heading',{name:question.body});
  expect(screen.getByRole('button',{name:'Пояснення'})).toBeDisabled();expect(explanationCalls()).toHaveLength(0);
  fireEvent.click(screen.getByRole('button',{name:/Synthetic A/}));await screen.findByText('Правильно! Так тримати.');fireEvent.click(screen.getByRole('button',{name:'Пояснення'}));
  await screen.findByText(rule.body);expect(screen.getByText(rule.application_text)).toBeVisible();expect(screen.getByText(/Відповідно до пункту 1.10/)).toBeVisible();
  fireEvent.click(screen.getByRole('button',{name:'Перейти до теорії'}));await screen.findByRole('button',{name:'Повернутися до тесту'});
  await waitFor(()=>expect(document.querySelector('[data-screen="theory-section"]')).toBeInTheDocument());expect(location.hash).toBe('#theory/section/1/synthetic-locator');
  fireEvent.click(screen.getByRole('button',{name:'Повернутися до тесту'}));await screen.findByRole('heading',{name:question.body});
  expect(screen.getByRole('button',{name:/Synthetic A/})).toBeDisabled();expect(screen.getByText('Правильно! Так тримати.')).toBeVisible();
  expect(vi.mocked(fetch).mock.calls.filter(([u])=>String(u).startsWith('/api/answers'))).toHaveLength(1);
 });
 it.each(['pending','no_direct_rule'])('never displays a retrieved rule for %s',async status=>{
  const original=vi.mocked(fetch).getMockImplementation()!;
  vi.mocked(fetch).mockImplementation((url,init)=>String(url).endsWith('/explanation')?ok({status,rules:[]}):original(url,init));
  render(<ExplanationPanel runId="synthetic" questionId={1}/>);await screen.findByText(/Пояснення готується/);
  expect(screen.queryByText(rule.body)).not.toBeInTheDocument();expect(screen.queryByRole('button',{name:'Перейти до теорії'})).not.toBeInTheDocument();
 });
 it.each([{section:33,code:'3.34',label:'дорожній знак'},{section:34,code:'1.2',label:'дорожня розмітка'}])('labels appendix $section as an appendix instead of inventing a numbered rule',async({section,code,label})=>{
  const original=vi.mocked(fetch).getMockImplementation()!;const open=vi.fn();
  vi.mocked(fetch).mockImplementation((url,init)=>String(url).endsWith('/explanation')?ok({status:'ready',rules:[{...rule,section_number:section,point_code:code}]}):original(url,init));
  render(<ExplanationPanel runId="synthetic" questionId={1} onOpenRule={open}/>);
  expect(await screen.findByRole('heading',{name:`Відповідно до розділу ${section} ПДР України — ${label} ${code}`})).toBeVisible();
  expect(screen.queryByText(`Відповідно до пункту ${code} ПДР України`)).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('button',{name:'Перейти до теорії'}));expect(open).toHaveBeenCalledWith(section,rule.locator);
 });
 it('shows a retryable error if the server denies the explanation',async()=>{
  vi.stubGlobal('fetch',vi.fn((url:string)=>url==='/api/session'?ok({csrf_token:'synthetic'}):Promise.resolve({ok:false,status:403,json:async()=>({})} as Response)));
  render(<ExplanationPanel runId="synthetic" questionId={1}/>);await screen.findByRole('alert');expect(screen.queryByText(rule.body)).not.toBeInTheDocument();
 });
 it.each([28,33,34])('does not invent a point number for an unnumbered scope paragraph of section %s',async section=>{
  const original=vi.mocked(fetch).getMockImplementation()!;
  vi.mocked(fetch).mockImplementation((url,init)=>String(url).endsWith('/explanation')?ok({status:'ready',rules:[{...rule,section_number:section,point_code:''}]}):original(url,init));
  render(<ExplanationPanel runId="synthetic" questionId={1}/>);
  expect(await screen.findByRole('heading',{name:`Відповідно до розділу ${section} ПДР України`})).toBeVisible();
  expect(screen.queryByText(/дорожній знак|дорожня розмітка/)).not.toBeInTheDocument();
 });
});
