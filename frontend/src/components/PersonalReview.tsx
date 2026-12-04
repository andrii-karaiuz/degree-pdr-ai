import { useEffect, useState } from 'react';
import { ArrowLeft, BookOpen, Play } from 'lucide-react';
import { categoryQuery, personal } from '../api';
import type { CategoryCode, ReviewOutcome, ReviewProgressData } from '../types';
import { duration, normativeNumber, ruleLink } from '../theory';
import type { Lecture, NormativeContext, RuleBlock, RuleLabel } from '../theory';
import { TheoryBlocks } from './TheoryBlocks';
import { YouTubePlayer } from './YouTubePlayer';
import { Loading, Notice } from './Shared';
import { ReviewProgress } from './ReviewProgress';
import { ReviewThematicMaterial, type ThematicMaterial } from './ReviewThematicMaterial';
import '../personal-review.css';

type Plan = {id:string;study_day:string;reason:'new'|'mistakes'|'practice';question_ids:number[];
  run_id:string|null;completed_at:string|null;outcome:ReviewOutcome['outcome']|null;next_day:string|null};
type Video = {video_id:number;title:string;start_seconds:number;end_seconds:number};
type RuleReference={block_id:number;title:string;sign:string|null;locator:string;section_number:number};
type LessonRule=RuleBlock&{section_number:number};
export const webTheoryQuery=import.meta.env.MODE==='android'||import.meta.env.MODE==='google-play'?'':'?web_theory=true';
export type ReviewBlock = {block_id:number|null;title:string;sign:string|null;locator:string|null;section_number:number;
  section_title:string;group_title:string|null;due_on:string|null;plan?:Plan;
  question_ids?:number[];video:Video|null;result?:{correct:number;incorrect:number};
  stage_type?:'theory'|'questions'|'thematic';rule_refs?:RuleReference[];question_rules?:Record<number,RuleReference>;videos?:Video[];
  material?:{rules:LessonRule[];explanation:string}|null;
  web_theory?:NormativeContext;
  thematic_material?:ThematicMaterial;
  decision?:{theory:'brief'|'full'|'none';coaching?:{state:'neutral'|'difficult'|'confident'};guided_theory?:boolean}|null};
export type ReviewStage='rule'|'quiz'|'result';
export type ReviewLocation={block:number|null;demo:boolean;stage:ReviewStage;lesson?:string;section?:number};
type ReviewList={has_history?:boolean;blocks:ReviewBlock[]};
type Section = {id:string|null;section_number:number;section_title:string;regulation_section?:boolean;status:'new'|'active'|'complete'};
type SectionList = {sections:Section[];has_history:boolean};
type Lesson = {id:string;section_number:number;section_title:string;regulation_section?:boolean;current?:ReviewBlock;
  progress?:ReviewProgressData&{answered:number};
  result?:{correct:number;incorrect:number;needs_review:(Pick<ReviewBlock,'title'|'sign'>&{
    questions?:{id:number;source_key:string}[]})[];next_day:string|null;
    stages?:{run_id:string;title:string}[]}};
type ReviewProps = {
  route:ReviewLocation;categories:CategoryCode[];onBack:()=>void;onRoute:(route:ReviewLocation)=>void;
  onStart:(block:ReviewBlock,demo:boolean)=>void;onBegin:(section:number)=>void;
  onCategories:()=>void;onTests:()=>void;onTheory:()=>void;onInspect?:(id:string)=>void;starting:boolean;error:string;
};

export const reviewOutcomes={passed:'Добірку пройдено без помилок',mistakes:'Є помилки для повторення'};
const dateFormat=new Intl.DateTimeFormat('uk-UA',{dateStyle:'long',timeZone:'UTC'});
export function formatReviewDay(day:string){return dateFormat.format(new Date(day+'T00:00:00Z'));}
type RuleTitleData=Pick<ReviewBlock,'sign'|'title'|'thematic_material'|'material'>;
const theoryTitleFallback='Теоретичний матеріал';
const normalizeTitle=(value:string)=>value.replace(/\s+/g,' ').trim();

function isRuleText(title:string,body:string){
  // Older repeat plans receive either the rule text or its first 90 characters.
  const opening=body.split(' - ',1)[0].trim();
  const excerpt=Array.from(opening).slice(0,90).join('');
  return title===normalizeTitle(body)||title===normalizeTitle(opening)||title===normalizeTitle(excerpt);
}

export function ruleTitle(block:RuleTitleData,body?:string){
  const thematic=block.thematic_material;
  const title=normalizeTitle(thematic?.title?.trim()||block.title||'');
  const materials=[
    ...(body?[body]:block.material?.rules.map(rule=>rule.body)??[]),
    block.material?.explanation, thematic?.objective,
    ...(thematic?.sections.flatMap(section=>[section.text,section.detail])??[]),
  ];
  const label=block.sign?title.split(' · ').at(-1)??title:title;
  if(!label||label===theoryTitleFallback||materials.some(text=>text&&isRuleText(label,text)))return theoryTitleFallback;
  return block.sign?`Знак ${block.sign} — ${label}`:label;
}
export function rulePath(block:Pick<ReviewBlock,'section_title'|'group_title'>){
  const section=sectionTitle(block.section_title);
  return block.group_title?`${section} → ${block.group_title}`:section;
}
function sectionTitle(title:string){
  return title.toLocaleLowerCase('uk-UA').replace(/^./,s=>s.toLocaleUpperCase('uk-UA'));
}

export function PersonalReview(props:ReviewProps){
  return props.route.demo||props.route.block?<ReviewByRule {...props}/>:<ReviewBySection {...props}/>;
}

function ReviewBySection({route,categories,onBack,onRoute,onStart,onBegin,onCategories,onTests,onTheory,onInspect,starting,error}:ReviewProps){
  const {lesson,section}=route;
  const [data,setData]=useState<SectionList|Lesson>();
  const [failure,setFailure]=useState('');
  const [version,retry]=useState(0);
  useEffect(()=>{
    setData(undefined);setFailure('');
    const controller=new AbortController();
    const path=lesson?`/${lesson}?web_theory=true`:'?'+categoryQuery(categories);
    void personal<SectionList|Lesson>('/api/account/review/lessons'+path,{signal:controller.signal})
      .then(result=>{if(!controller.signal.aborted)setData(result);})
      .catch(e=>{if(!controller.signal.aborted)setFailure((e as Error).message);});
    return()=>controller.abort();
  },[categories,lesson,version]);
  const current=data&&'id' in data&&data.id===lesson?data:undefined;
  const list=!lesson&&data&&'sections' in data?data:undefined;
  const rows=list?.sections??[];
  const ordered=section?[...rows].sort((a,b)=>Number(b.section_number===section)-Number(a.section_number===section)):rows;
  const home=()=>onRoute({block:null,demo:false,stage:'rule'});
  return <section className="personal-review" data-screen="personal-review">
    <button className="back-link" onClick={onBack}><ArrowLeft size={16}/> Назад</button>
    {failure?<Notice retry={()=>retry(v=>v+1)}>{failure}</Notice>:current?.current?
      <ReviewLesson key={current.current.plan?.id} block={current.current} demo={false}
        onStart={()=>onStart(current.current!,false)} starting={starting} error={error} inSection progress={current.progress}/>:
      current?.result?<LessonResult lesson={current} onBack={home} onInspect={onInspect}/>:
      <>
        <h1>Повторення</h1>
        {!list?<Loading text="Завантажуємо заняття…"/>:ordered.length?
          <ul className="review-list">{ordered.map(item=><li key={item.section_number}>
            <div><p className="review-path">{item.regulation_section===false?`Тема ${item.section_number}`:`Розділ ${item.section_number} ПДР`}</p>
              <h2>{sectionTitle(item.section_title)}</h2></div>
            <button type="button" className={item.status==='complete'?'button secondary':'button primary'} disabled={starting}
              onClick={()=>item.id?onRoute({lesson:item.id,block:null,demo:false,stage:'rule'}):onBegin(item.section_number)}>
              {item.status==='complete'?'Результат':item.status==='active'?'Продовжити':'Почати'}
            </button>
          </li>)}</ul>:
          !categories.length?<p>Оберіть навчальні категорії, щоб скласти добірку. <button className="text-button" onClick={onCategories}>Обрати категорії</button></p>:
          list.has_history?<p>На цей навчальний день немає запланованих повторень.</p>:<ReviewEmpty onTests={onTests} onTheory={onTheory}/>}
        {error&&<Notice>{error}</Notice>}
      </>}
  </section>;
}

function ReviewEmpty({onTests,onTheory}:{onTests:()=>void;onTheory:()=>void}){
  return <div className="review-empty">
    <BookOpen size={24} aria-hidden="true"/>
    <p>Поки немає матеріалів для повторення. Пройдіть перший тест або почніть вивчати теорію.</p>
    <div className="account-actions"><button className="button primary" onClick={onTests}>До тестів</button>
      <button className="button secondary" onClick={onTheory}>До теорії</button></div>
  </div>;
}

function LessonResult({lesson,onBack,onInspect}:{lesson:Lesson;onBack:()=>void;onInspect?:(id:string)=>void}){
  const result=lesson.result!;
  return <section className="review-lesson review-summary" aria-labelledby="review-summary-title">
    <p className="review-path">{lesson.regulation_section===false?`Тема ${lesson.section_number}`:`Розділ ${lesson.section_number} ПДР`}</p>
    <h1 id="review-summary-title">{sectionTitle(lesson.section_title)}</h1>
    <p>Заняття завершено</p>
    <dl><div><dt>Правильні відповіді</dt><dd>{result.correct}</dd></div>
      <div><dt>Неправильні відповіді</dt><dd>{result.incorrect}</dd></div></dl>
    {result.needs_review.length?<><h2>Ще варто закріпити</h2><ul>
      {result.needs_review.map(rule=><li key={rule.title}>{ruleTitle(rule)}
        {!!rule.questions?.length&&<small className="review-missed-numbers">
          {rule.questions.map(question=>`№ ${question.source_key}`).join(' · ')}
        </small>}
      </li>)}</ul></>:<p>Матеріал закріплено.</p>}
    {result.next_day&&<p>Наступне повторення — {formatReviewDay(result.next_day)}</p>}
    {onInspect&&!!result.stages?.length&&<details><summary>Розбір запитань</summary><ul>
      {result.stages.map((stage,index)=><li key={stage.run_id}>
        <button className="text-button" onClick={()=>onInspect(stage.run_id)}>Етап {index+1} · {stage.title}</button>
      </li>)}
    </ul></details>}
    <button className="button primary" onClick={onBack}>До списку повторень</button>
  </section>;
}

function ReviewByRule({route,categories,onBack,onRoute,onStart,onBegin,onCategories,onTests,onTheory,starting,error}:ReviewProps) {
  const {block,demo,stage}=route;
  const [data,setData]=useState<ReviewList>();
  const [failure,setFailure]=useState('');
  const [version,retry]=useState(0);
  const showingResult=!demo&&!!block&&stage==='result';
  const resuming=!demo&&!!block&&stage==='quiz';
  useEffect(()=>{
    setData(undefined);setFailure('');
    if(!categories.length&&demo)return;
    const controller=new AbortController(),query=new URLSearchParams(categoryQuery(categories));
    if(block)query.set('block_id',String(block));
    if(showingResult)query.set('result','true');
    if(resuming)query.set('resume','true');
    void personal<ReviewList>(`/api/account/review${demo?'/demo':''}?`+query,{signal:controller.signal})
      .then(result=>{if(!controller.signal.aborted)setData(result);})
      .catch(e=>{if(!controller.signal.aborted)setFailure((e as Error).message);});
    return()=>controller.abort();
  },[categories,block,demo,showingResult,resuming,version]);
  const current=block?data?.blocks.find(item=>item.block_id===block):undefined;
  function rows(items:ReviewBlock[]){
    return <ul className="review-list">{items.map(item=>{
      const plan=item.plan, done=!!plan?.completed_at&&!!plan.next_day;
      const reason=demo?'Приклад навчального блоку':plan?.reason==='mistakes'?'Є помилки':item.due_on?'Час повторити':'Закріплення знань';
      const count=plan?.question_ids.length??item.question_ids?.length??0;
      return <li key={item.block_id}>
        <div><p className="review-path">{item.group_title??`Розділ ${item.section_number} ПДР`}</p><h2>{ruleTitle(item)}</h2>
          <p className="cabinet-muted">{done?`Наступне повторення — ${formatReviewDay(plan!.next_day!)}`:
            `${plan?.run_id?'Повторення не завершено':reason} · Запитань: ${count}`}</p></div>
        <button className={done?'button secondary':'button primary'} disabled={starting}
          onClick={()=>onRoute({block:item.block_id,demo,stage:done?'result':'rule'})}>
          {done?'Результат':plan?.run_id?'Продовжити':'Почати'}
        </button>
      </li>;
    })}</ul>;
  }
  return <section className="personal-review" data-screen="personal-review">
    <button className="back-link" onClick={onBack}><ArrowLeft size={16}/> Назад</button>
    {current?<ReviewLesson key={current.block_id} block={current} demo={demo}
      onStart={()=>demo?onStart(current,true):onBegin(current.section_number)} starting={starting} error={error}
      onBackToPlan={()=>onRoute({block:null,demo,stage:'rule'})}/>:
      <>
        <h1>{demo?'Тестовий режим повторення':'Повторення'}</h1>
        {demo&&<p className="cabinet-muted">Результати тестового режиму не входять до навчальної історії.</p>}
        {(!categories.length&&(demo||data&&!data.blocks.length))?<p>Оберіть навчальні категорії, щоб скласти добірку. <button className="text-button" onClick={onCategories}>Обрати категорії</button></p>:
          failure?<Notice retry={()=>retry(v=>v+1)}>{failure}</Notice>:!data?<Loading text="Готуємо план повторення…"/>:
          data.blocks.length?<>
            {rows(data.blocks.slice(0,5))}
            {data.blocks.length>5&&<details><summary>У черзі ще {data.blocks.length-5}</summary>{rows(data.blocks.slice(5))}</details>}
          </>:demo?<p>Немає демозапитань для вибраних категорій.</p>:data.has_history?<p>На цей навчальний день немає запланованих повторень.</p>:
            <ReviewEmpty onTests={onTests} onTheory={onTheory}/>}
        {error&&<Notice>{error}</Notice>}
      </>}
  </section>;
}

export function ReviewLesson({block,demo,onStart,starting,error,onBackToPlan,inSection=false,progress,pilotProgress=false}:{
  block:ReviewBlock;demo:boolean;onStart:()=>void;
  starting:boolean;error:string;onBackToPlan?:()=>void;inSection?:boolean;
  progress?:ReviewProgressData&{answered:number};pilotProgress?:boolean;
}) {
  if(block.plan?.completed_at&&block.result)return <div className="review-lesson">
    <h1>Результат повторення</h1><p>{ruleTitle(block)}</p>
    <p>Правильні: {block.result.correct} · Помилки: {block.result.incorrect}</p>
    {block.plan.outcome&&<p>{reviewOutcomes[block.plan.outcome]}.</p>}
    {block.plan.outcome!=='passed'&&<p>Це правило ще варто повторити.</p>}
    {block.plan.next_day&&<p>Наступне повторення — {formatReviewDay(block.plan.next_day)}</p>}
    <button className="button primary" onClick={onBackToPlan}>До списку повторень</button>
  </div>;
  const canStart=demo||!!block.plan&&!block.plan.completed_at;
  const questionsOnly=block.stage_type==='questions';
  const showTheory=!pilotProgress||block.decision?.theory!=='none';
  const action=starting?'Завантажуємо…':!demo&&!inSection?'Відкрити заняття розділу':
    block.plan?.run_id?'Продовжити перевірку знань':questionsOnly?'Перейти до запитань':'Перевірити знання';
  const reminder=block.decision?.theory==='brief'&&
    (!!block.material?.explanation||!!block.decision.coaching);
  const refs=block.rule_refs??(block.block_id&&block.locator?[{
    block_id:block.block_id,title:block.title,sign:block.sign,locator:block.locator,section_number:block.section_number,
  }]:[]);
  const labels=block.web_theory?.labels;
  const label=refs.length===1?labels?.[refs[0].block_id]:undefined;
  const title=label?presentationTitle(label,ruleTitle(block),block):ruleTitle(block);
  const path=rulePath(block);
  const rules=<LessonTheory rules={block.web_theory?.rules??block.material?.rules??[]} references={refs} title={title} labels={labels}
    showReferenceNumber={!pilotProgress}
    illustrationLimit={block.decision?.guided_theory?6:
      block.decision?.coaching?.state==='difficult'?4:Math.max(2,Math.min(refs.length,4))}/>;
  const videos=block.videos?.length?block.videos:block.video?[block.video]:[];
  return <div className="review-lesson">
    {(demo||pilotProgress||path!==title)&&<p className="review-path">{demo?'Демонстрація · ':''}{path}</p>}
    <h1>{title}</h1>
    {label?.number&&<p className="review-path review-rule-number">{normativeNumber(label)}</p>}
    {progress&&<ReviewProgress progress={progress} answered={progress.answered} topicReview={pilotProgress}/>}
    {canStart&&inSection&&!block.decision&&<button type="button" className="text-button review-quick-start" disabled={starting}
      onClick={onStart}>Одразу до запитань</button>}
    {showTheory&&<>{block.thematic_material?<ReviewThematicMaterial material={block.thematic_material} parentTitle={title}
      brief={block.decision?.theory==='brief'}/>:!questionsOnly&&!reminder&&rules}
    {block.material?.explanation&&<aside className="review-tip"><strong>На що звернути увагу</strong><p>{block.material.explanation}</p></aside>}
    {reminder&&refs.length>1&&<ul>{refs.map(ref=><li key={ref.block_id}>{referenceTitle(ref,block.material?.rules,labels)}</li>)}</ul>}
    {reminder&&!block.thematic_material&&<details className="review-full-rule"><summary>Текст ПДР та ілюстрації</summary>{rules}</details>}</>}
    {videos.map(video=><ReviewClip key={`${video.video_id}-${video.start_seconds}-${video.end_seconds}`} video={video} demo={demo}/>)}
    {showTheory&&!demo&&refs.length===1&&<a className="text-button" href={ruleLink(refs[0].section_number,refs[0].locator)}>Читати повний матеріал у теорії</a>}
    {showTheory&&!demo&&refs.length>1&&<details className="review-theory-links">
      <summary>Читати повний матеріал у теорії</summary>
      <ul>{refs.map(ref=><li key={ref.block_id}><a href={ruleLink(ref.section_number,ref.locator)}>{referenceTitle(ref,block.material?.rules,labels)}</a></li>)}</ul>
    </details>}
    {!canStart&&block.due_on&&<p className="cabinet-muted">Наступне повторення — {formatReviewDay(block.due_on)}</p>}
    {error&&<Notice>{error}</Notice>}
    {canStart&&<div className="account-actions review-step-actions">
      <button className="button primary" disabled={starting} onClick={onStart}>
        {action}
      </button>
    </div>}
  </div>;
}

function presentationTitle(label:RuleLabel,original:string,block:Pick<ReviewBlock,'section_title'|'group_title'>){
  return label.title||(original!==theoryTitleFallback&&!/^Пункт\s+[\d.]/u.test(original)?original:
    sectionTitle(block.group_title||block.section_title));
}

function referenceTitle(ref:RuleReference,rules:LessonRule[]=[],labels?:Record<number,RuleLabel>){
  const label=labels?.[ref.block_id];
  if(label?.title)return label.title;
  if(label?.number)return normativeNumber(label);
  const rule=rules.find(rule=>rule.id===ref.block_id);
  const title=ruleTitle(ref,rule?.body);
  return title===theoryTitleFallback&&rule?.number?`Пункт ${rule.number}`:title;
}

function LessonTheory({rules,references,title,illustrationLimit,labels,showReferenceNumber}:{rules:LessonRule[];references:RuleReference[];
  title:string;illustrationLimit:number;labels?:Record<number,RuleLabel>;showReferenceNumber:boolean}){
  const [expanded,setExpanded]=useState(false);
  const all=rules.flatMap(rule=>rule.illustrations??[]);
  const primary=rules.map(rule=>rule.illustrations?.[0]?.id).filter((id):id is number=>id!==undefined);
  const shown=new Set([...new Set([...primary,...all.map(item=>item.id)])].slice(0,illustrationLimit));
  const remaining=new Set(all.map(item=>item.id)).size>shown.size;
  if(!rules.length)return <p>Фрагмент доступний у читачі ПДР.</p>;
  return <>
    {rules.map(rule=>{
      const ref=references.find(item=>item.block_id===rule.id);
      const illustrations=expanded?rule.illustrations:rule.illustrations?.filter(item=>shown.has(item.id));
      const subtitle=ref&&references.length>1?(labels?referenceTitle(ref,rules,labels):ruleTitle(ref,rule.body)):undefined;
      return <div key={rule.id} className="review-theory-item">
        {subtitle&&subtitle!==title&&subtitle!==theoryTitleFallback&&<h2>{subtitle}</h2>}
        {showReferenceNumber&&ref&&references.length>1&&labels?.[ref.block_id]?.title&&labels[ref.block_id].number&&
          <p className="review-path review-rule-number">{normativeNumber(labels[ref.block_id])}</p>}
        <TheoryBlocks blocks={[{...rule,illustrations}]} sectionNumber={rule.section_number} fontSize={18} reviewExcerpt/>
      </div>;
    })}
    {remaining&&<button type="button" className="text-button" aria-expanded={expanded} onClick={()=>setExpanded(!expanded)}>
      {expanded?'Показати менше ілюстрацій':'Показати всі ілюстрації'}
    </button>}
  </>;
}

function ReviewClip({video,demo}:{video:Video;demo:boolean}){
  const [lecture,setLecture]=useState<Lecture>();
  const [loading,setLoading]=useState(false);
  const [error,setError]=useState('');
  async function open(){
    setLoading(true);setError('');
    try{
      setLecture(await personal<Lecture>(`/api/theory/videos/${video.video_id}?start=${video.start_seconds}&end=${video.end_seconds}`));
    }catch(e){setError((e as Error).message);}finally{setLoading(false);}
  }
  return <div className="review-video">
    <h2>Відеопояснення</h2>
    <p className="review-video-title">{video.title}</p>
    <p className="cabinet-muted">{duration(video.start_seconds)}–{duration(video.end_seconds)} · Необов’язково</p>
    {lecture?<YouTubePlayer video={lecture} start={video.start_seconds} end={video.end_seconds} trackStudy={!demo}/>:
      <button className="button secondary" onClick={()=>void open()} disabled={loading}><Play size={16}/>{loading?'Завантажуємо…':'Переглянути відео'}</button>}
    {error&&<Notice>{error}</Notice>}
  </div>;
}
