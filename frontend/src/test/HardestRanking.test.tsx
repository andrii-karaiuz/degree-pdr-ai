import {fireEvent,render,screen} from '@testing-library/react';
import {beforeEach,describe,expect,it,vi} from 'vitest';
import {DifficultQuestions} from '../components/DifficultQuestions';
import {ExplanationPanel} from '../components/ExplanationPanel';
import {resetAnonymousSession} from '../api';
const first={id:1,topic_id:1,source_key:'99:1',body:'Synthetic ranked question',images:[],options:[{ordinal:1,body:'Synthetic A'}],ranking:{position:1,initial_rank:1,initial_score:120,current_score:120,learner_profiles:0,first_errors:0,error_percent:null}};
const payload={items:[first],total:1,max_questions:100,seed_count:80,minimum_profiles:20,source:'reviewed_video_prior_and_local_history',method:'smoothed_first_answer_blend_v1',status:'ready',calculated_at:'2026-11-18T00:00:00Z'};
const ok=(data:unknown)=>Promise.resolve({ok:true,json:async()=>data} as Response);
beforeEach(()=>{resetAnonymousSession();vi.stubGlobal('fetch',vi.fn((url:string)=>url==='/api/session'?ok({csrf_token:'synthetic'}):ok(payload)));});
describe('Dynamic hardest collection',()=>{
 it('offers the nested capped school collection and starts its exact approved questions',async()=>{
  vi.mocked(fetch).mockImplementation((url)=>url==='/api/session'?ok({csrf_token:'synthetic'}):ok({...payload,max_questions:100,collection:'author',items:[{...first,ranking:{...first.ranking,position:null,initial_rank:null,initial_score:null,selection_source:'editorial_addition'}}]}));
  const start=vi.fn();render(<DifficultQuestions collection="author" onBack={vi.fn()} onCollectionChange={vi.fn()} onStart={start} starting={false} startError=""/>);
  expect(await screen.findByRole('heading',{name:'100 найпоширеніших помилок'})).toBeVisible();await screen.findByText(first.body);
  expect(vi.mocked(fetch).mock.calls.some(([u])=>String(u)==='/api/editorial-questions')).toBe(true);
  expect(screen.queryByLabelText('Рейтинг')).not.toBeInTheDocument();expect(screen.queryByText('Про рейтинг')).not.toBeInTheDocument();
  expect(screen.getByRole('tab',{name:'Додаткові 100 від автошколи'})).toHaveAttribute('aria-selected','true');expect(screen.getByText('№ 1 · 99:1')).toBeVisible();
  fireEvent.click(screen.getByRole('button',{name:/Пройти всі/}));expect(start).toHaveBeenCalledWith(expect.objectContaining({title:'Додаткові 100 запитань автошколи'}),[1]);
 });
 it('labels priors as scores, renders no invented errors or video hint and starts the exact list',async()=>{
  const start=vi.fn();render(<DifficultQuestions onBack={vi.fn()} onCollectionChange={vi.fn()} onStart={start} starting={false} startError=""/>);
  await screen.findByText(first.body);expect(screen.getByText('Складність: 120.0')).toBeVisible();
  expect(screen.queryByText(/Помилки: 120/)).not.toBeInTheDocument();expect(screen.queryByRole('link')).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('button',{name:/Пройти всі/}));expect(start).toHaveBeenCalledWith(expect.objectContaining({question_count:1}),[1]);
 });
 it('requests the global list without sorting and places both tabs directly below the heading',async()=>{
  const change=vi.fn();render(<DifficultQuestions onBack={vi.fn()} onCollectionChange={change} onStart={vi.fn()} starting={false} startError=""/>);
  await screen.findByText(first.body);
  expect(vi.mocked(fetch).mock.calls.some(([u])=>u==='/api/difficult-questions')).toBe(true);
  expect(screen.queryByText('Фільтри')).not.toBeInTheDocument();expect(screen.queryByRole('combobox')).not.toBeInTheDocument();
  expect(screen.queryByText('За версією застосунку')).not.toBeInTheDocument();expect(screen.queryByText('Про рейтинг')).not.toBeInTheDocument();
  const heading=screen.getByRole('heading',{name:'100 найпоширеніших помилок'}),tabs=screen.getByRole('tablist');
  expect(heading.nextElementSibling).toBe(tabs);expect(screen.getAllByRole('tab')).toHaveLength(2);
  expect(document.querySelector('.additional-hundred-link')).not.toBeInTheDocument();
  expect(screen.getByRole('tab',{name:'Основні 100'})).toHaveAttribute('aria-selected','true');
  fireEvent.click(screen.getByRole('tab',{name:'Додаткові 100 від автошколи'}));expect(change).toHaveBeenCalledWith('author');
 });
 it('reports the actual deficit and does not label an incomplete hundred as complete',async()=>{
  render(<DifficultQuestions onBack={vi.fn()} onCollectionChange={vi.fn()} onStart={vi.fn()} starting={false} startError=""/>);
  expect(await screen.findByText('До повної сотні бракує 99 запитань.')).toBeVisible();expect(screen.queryByText('Основні: 1 / 100')).not.toBeInTheDocument();expect(screen.getByRole('button',{name:'Пройти всі'})).toHaveClass('ranking-start-all');
 });
 it('shows external video timestamps only inside the authorized after-answer explanation payload',async()=>{
  const url='https://www.youtube.com/watch?v=-CiGBr0obCI&t=435s';
  vi.mocked(fetch).mockImplementation((u)=>u==='/api/session'?ok({csrf_token:'synthetic'}):ok({status:'ready',rules:[],video_sources:[{youtube_id:'-CiGBr0obCI',title:'Synthetic source',url,start_seconds:435,note:'Synthetic source caveat'}]}));
  render(<ExplanationPanel runId="synthetic" questionId={1}/>);
  const link=await screen.findByRole('link',{name:'Synthetic source · 7:15'});
  expect(link).toHaveAttribute('href',url);expect(link).toHaveAttribute('target','_blank');expect(link).toHaveAttribute('rel','noopener noreferrer');
 });
});
