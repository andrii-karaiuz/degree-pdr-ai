import { fireEvent, render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { personal } from '../api';
import { PersonalReview, ReviewLesson } from '../components/PersonalReview';
import { PilotFullTraining } from '../components/PilotFullTraining';
import { TestFormats } from '../components/TestFormats';
import type { CategoryCode } from '../types';

vi.mock('../api',async original=>({...await original<typeof import('../api')>(),personal:vi.fn()}));

const props={categories:['B'] as CategoryCode[],onBack:vi.fn(),onRoute:vi.fn(),onStart:vi.fn(),onBegin:vi.fn(),
  onCategories:vi.fn(),onTests:vi.fn(),onTheory:vi.fn(),starting:false,error:''};

it('keeps the full rule in the material and replaces a generated excerpt with a neutral heading',()=>{
  const body='Сигнали світлофорів, крім жовтого миготливого, мають перевагу перед дорожніми знаками пріоритету.';
  const rule={id:1,locator:'signals',number:null,body,kind:'paragraph',group_code:null,source_anchor:null,cells:null,section_number:8};
  const block={block_id:1,title:body.slice(0,90),sign:null,locator:rule.locator,section_number:8,
    section_title:'Регулювання дорожнього руху',group_title:null,due_on:null,video:null,
    stage_type:'theory' as const,material:{rules:[rule],explanation:''}};
  const lessonProps={demo:false,onStart:vi.fn(),starting:false,error:''};
  const {rerender}=render(<ReviewLesson {...lessonProps} block={block}/>);
  expect(screen.getByRole('heading',{name:'Теоретичний матеріал'})).toBeVisible();
  expect(screen.getAllByText(body,{exact:true})).toHaveLength(1);
  rerender(<ReviewLesson {...lessonProps} block={{...block,title:body}}/>);
  expect(screen.getByRole('heading',{name:'Теоретичний матеріал'})).toBeVisible();
  expect(screen.getAllByText(body,{exact:true})).toHaveLength(1);
  const title='Перевага сигналів світлофора перед дорожніми знаками пріоритету під час регулювання руху';
  rerender(<ReviewLesson {...lessonProps} block={{...block,title}}/>);
  expect(screen.getByRole('heading',{name:title})).toBeVisible();
});

it('opens repetition without requesting an algorithm from the learner',async()=>{
  vi.mocked(personal).mockResolvedValue({sections:[{id:null,section_number:1,section_title:'Загальні положення',status:'new'}]});
  const open=vi.fn();
  const menu=render(<TestFormats topics={[]} onTopics={()=>{}} onAdaptive={open}/>);
  fireEvent.click(screen.getByRole('button',{name:'Повторення'}));
  expect(open).toHaveBeenCalledOnce();
  menu.unmount();
  render(<PersonalReview {...props} route={{block:null,demo:false,stage:'rule'}}/>);
  fireEvent.click(await screen.findByRole('button',{name:'Почати'}));
  expect(props.onBegin).toHaveBeenCalledWith(1);
  expect(screen.queryByRole('combobox')).not.toBeInTheDocument();
  expect(screen.queryByText(/Адаптивне|Аналітичне|Спосіб добору/)).not.toBeInTheDocument();
});

it('shows the source hierarchy with an editorial heading and a secondary point number',()=>{
  const base={group_code:null,source_anchor:null,cells:null,section_number:2};
  const intro={...base,id:1,locator:'parent',number:'2.3',kind:'clause',body:'2.3. Для забезпечення безпеки водій зобов’язаний:'};
  const child={...base,id:2,locator:'child',number:'а)',kind:'paragraph',body:'а) перед виїздом перевірити технічний стан;'};
  const reference={block_id:1,title:'Пункт 2.3',sign:null,locator:'parent',section_number:2};
  const review={...reference,section_title:'Обов’язки і права водіїв',group_title:null,due_on:null,video:null,
    stage_type:'theory' as const,rule_refs:[reference],material:{rules:[intro],explanation:''},
    web_theory:{rules:[intro,child],labels:{1:{title:'Обов’язки водія',number:'2.3',is_sign:false,is_marking:false}}},
    plan:{id:'stage',study_day:'2026-12-01',reason:'practice' as const,question_ids:[7],outcome:null,next_day:null,run_id:null,completed_at:null}};
  render(<ReviewLesson block={review} demo={false} inSection pilotProgress onStart={vi.fn()} starting={false} error=""/>);
  expect(screen.getByRole('heading',{name:'Обов’язки водія'})).toBeVisible();
  expect(screen.getByText('Пункт 2.3 ПДР України')).toBeVisible();
  expect(screen.getAllByText(intro.body)).toHaveLength(1);
  expect(screen.getByText(child.body)).toBeVisible();
  expect(screen.getByRole('button',{name:'Перевірити знання'})).toBeVisible();
  expect(screen.getByRole('link',{name:'Читати повний матеріал у теорії'})).toBeVisible();
});

it('shows the two definitions and expands all six figures with one knowledge check',async()=>{
  const refs=[{block_id:1,title:'Дорога',sign:null,locator:'a1',section_number:1},
    {block_id:2,title:'Проїзна частина',sign:null,locator:'a2',section_number:1}];
  const illustrations=(from:number)=>[from,from+1,from+2].map(id=>({id,point_code:'1.10',title:`Схема ${id}`,
    source_url:'https://example.org/figure',copyright_holder:'Тестове джерело',status:'approved',url:`/api/theory/illustrations/${id}`}));
  const rules=refs.map((ref,index)=>({id:ref.block_id,locator:ref.locator,body:`${ref.title} — визначення`,
    kind:'paragraph',section_number:1,illustrations:illustrations(1+index*3)}));
  vi.mocked(personal).mockResolvedValue({id:'lesson',current:{block_id:1,title:'Дорога та проїзна частина',
    section_title:'Загальні положення',section_number:1,rule_refs:refs,stage_type:'theory',material:{rules},
    plan:{id:'stage',question_ids:[1,2]},video:null},
    progress:{answered:7,before:7,total:20,stage:2,stages:5}});
  render(<PersonalReview {...props} route={{block:null,demo:false,stage:'rule',lesson:'lesson'}}/>);
  expect(await screen.findByRole('heading',{name:'Дорога та проїзна частина'})).toBeVisible();
  expect(screen.getAllByRole('img')).toHaveLength(2);
  expect(document.querySelectorAll('figcaption')).toHaveLength(0);
  expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuemax','20');
  fireEvent.click(screen.getByRole('button',{name:'Показати всі ілюстрації'}));
  expect(screen.getAllByRole('img')).toHaveLength(6);
  expect(screen.getAllByRole('button',{name:'Перевірити знання'})).toHaveLength(1);
  expect(screen.getByText('Читати повний матеріал у теорії')).toBeVisible();
  fireEvent.click(screen.getByRole('button',{name:'Показати менше ілюстрацій'}));
  expect(screen.getAllByRole('img')).toHaveLength(2);
});

it('opens technical theory and its source from the existing lesson',async()=>{
  const block={block_id:null,title:'Механізми двигуна',stage_type:'thematic',section_number:49,
    section_title:'Будова автомобіля',plan:{id:'stage',question_ids:[2006,2007]},video:null,
    thematic_material:{objective:'Розрізняти два механізми',sections:[{heading:'Газорозподіл',
      text:'Кулачки керують клапанами.'}],sources:[{title:'Посібник ВНТУ',
      url:'https://web.posibnyky.vntu.edu.ua/fmbt/avto3_zelinskij_metodvkaz_labrob_avtomob1/p1.html'}]},
    decision:{theory:'brief',coaching:{state:'confident'}}};
  const start=vi.fn();
  vi.mocked(personal).mockResolvedValue({id:'technical',current:block});
  render(<PersonalReview {...props} onStart={start} route={{block:null,demo:false,stage:'rule',lesson:'technical'}}/>);
  expect(await screen.findByRole('heading',{name:'Механізми двигуна'})).toBeVisible();
  expect(screen.getByText('Ключові поняття').closest('details')).not.toHaveAttribute('open');
  fireEvent.click(screen.getByText('Джерело та повний матеріал'));
  expect(screen.getByRole('link',{name:'Посібник ВНТУ'})).toHaveAttribute('href',block.thematic_material.sources[0].url);
  expect(screen.queryByText('Текст ПДР та ілюстрації')).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('button',{name:'Перевірити знання'}));
  expect(start).toHaveBeenCalledWith(block,false);
});

it('opens an assigned clip without theory and resumes a started stage directly',async()=>{
  const plan={id:'pilot-plan',run_id:null as string|null,completed_at:null};
  const current={block_id:null,title:'Знаки пріоритету',stage_type:'questions',section_number:33,
    section_title:'Дорожні знаки',video:{video_id:1,title:'Знаки пріоритету',start_seconds:12,end_seconds:31},
    videos:[],plan,decision:{theory:'none'}};
  const run={id:'pilot-run',questions:[{id:10,source_key:'33.2:1',body:'Тестове запитання',images:[],options:[]}],
    answers:[],started_at:'2026-11-30T08:00:00Z',
    category_codes:['B'],run_type:'standard'};
  vi.mocked(personal).mockImplementation(async path=>path.split('?')[0].endsWith('/repeat')?
    {phase:'review',lesson:{plan:plan.id,current,progress:{total:15,answered:0,before:0,stage:1,stages:7}}}:
    {phase:'review',run});
  const topic={code:'33.2',title:'Знаки пріоритету',position:3,total:15,answered:15,correct:14,
    baseline_at:'2026-11-30T08:00:00Z',baseline_run:'baseline',reviewed_at:null,review_available:true,
    has_history:false,baseline_accuracy:93.33,review_accuracy:null,matched_before_accuracy:null,
    matched_after_accuracy:null,matched_delta_pp:null,baseline_seconds:320};
  const pilotProps={topics:[topic],onReload:async()=>{},onProgress:vi.fn(),onScreen:vi.fn(),exitRequested:false,
    onCancelExit:vi.fn(),onExit:()=>false,autoAdvance:false,soundEnabled:false};
  const first=render(<PilotFullTraining {...pilotProps}/>);
  fireEvent.click(screen.getByRole('button',{name:'Почати повторення'}));
  expect(await screen.findByRole('button',{name:'Переглянути відео'})).toBeVisible();
  expect(screen.getByText('Усе повторення теми: 0 із 15')).toBeVisible();
  expect(vi.mocked(personal)).not.toHaveBeenCalledWith(expect.stringContaining('/review/pilot-plan'),expect.anything());
  first.unmount();

  plan.run_id=run.id;
  const resumed=render(<PilotFullTraining {...pilotProps} topics={[{...topic,review_total:15}]}/>);
  fireEvent.click(screen.getByRole('button',{name:'Продовжити повторення'}));
  expect(await screen.findByLabelText('Поточне запитання')).toHaveTextContent('1 / 1');
  expect(screen.queryByRole('button',{name:'Переглянути відео'})).not.toBeInTheDocument();
  expect(screen.queryByRole('heading',{name:current.title})).not.toBeInTheDocument();
  expect(screen.getByRole('heading',{name:'Тестове запитання'})).toBeVisible();
  expect(pilotProps.onProgress).toHaveBeenLastCalledWith({answered:0,total:15});
  resumed.unmount();
});
