import {useEffect,useLayoutEffect,useState} from 'react';
import {accountCall} from '../accountApi';
import {personal} from '../api';
import {useQuiz} from '../hooks/useQuiz';
import type {AnswerResult,ReviewProgressData,ServerRun} from '../types';
import {BackLink} from './BackLink';
import {CompletedPractice} from './CompletedPractice';
import type {CompletedLocation} from './CompletedPractice';
import type {TestProgress} from './Layout';
import {ReviewLesson,webTheoryQuery} from './PersonalReview';
import type {ReviewBlock} from './PersonalReview';
import {Quiz} from './Quiz';
import {Results} from './Results';
import {Notice} from './Shared';
import {ruleLink} from '../theory';

export type PilotFullTopic={
  code:string; title:string; position:number; total:number; answered:number; correct:number;
  baseline_at:string|null; baseline_run:string|null; reviewed_at:string|null; review_available:boolean; has_history:boolean;
  baseline_accuracy:number|null; review_accuracy:number|null;
  review_total?:number; review_answered?:number; review_correct?:number; repeated_errors?:number;
  paired_questions?:number; matched_before_accuracy:number|null; matched_after_accuracy:number|null; matched_delta_pp:number|null;
  baseline_seconds:number|null; review_seconds?:number|null;
};
type Lesson={current:ReviewBlock;progress:ReviewProgressData&{answered:number};plan:string};
type OpenRun={phase:'baseline'|'review'|'overview';run?:ServerRun;lesson?:Lesson};
type TopicResult={total:number;answered:number;correct:number;stages:{run_id:string;total:number;answered:number;correct:number}[]};
export type PilotTrainingScreen='overview'|'quiz'|'results'|'answers'|'lesson';
export type PilotHistoricalRun={id:string;protocol_version:string;topic_code:string;title:string;phase:string;
  total:number;answered:number;correct:number;started_at:string;finished_at:string|null};

const base='/pilot';
const runPath='/api/account'+base+'/runs';
const transport:NonNullable<Parameters<typeof useQuiz>[0]>={
  read:(id,_page,signal)=>personal<ServerRun>(`${runPath}/${id}`,{signal}),
  answer:(question,ordinal,_elapsed,_categories,runId,attemptId)=>accountCall<AnswerResult>(base+'/answer','POST',{
    run_id:runId,attempt_id:attemptId,question_id:question.id,selected_ordinal:ordinal
  }),
  finish:id=>accountCall<{finished:boolean}>(`${base}/runs/${id}/finish`,'POST')
};

function hasReviewMaterial({current}:Lesson){
  if(current.plan?.run_id)return false;
  const videos=current.videos?.length||current.video;
  const theory=current.stage_type!=='questions'&&current.decision?.theory!=='none'&&
    (current.thematic_material||current.material?.rules.length||current.material?.explanation);
  return Boolean(videos||theory);
}

export function PilotFullTraining({topics,onReload,onProgress,onScreen,exitRequested,onCancelExit,onExit,autoAdvance,soundEnabled,compactReview=false}:{
  topics:PilotFullTopic[];onReload:()=>Promise<void>;onProgress:(progress:TestProgress|undefined)=>void;
  onScreen:(screen:PilotTrainingScreen)=>void;exitRequested:boolean;onCancelExit:()=>void;onExit:()=>boolean;
  autoAdvance:boolean;soundEnabled:boolean;compactReview?:boolean;
}){
  const webReview=compactReview&&!!webTheoryQuery;
  const [completion,setCompletion]=useState<{runId:string;result:TopicResult}>();
  const quiz=useQuiz(webReview?{...transport,finish:async id=>{
    const result=await accountCall<{finished:boolean;topic_result?:TopicResult}>(`${base}/runs/${id}/finish${webTheoryQuery}`,'POST');
    if(result.topic_result)setCompletion({runId:id,result:result.topic_result});
    return result;
  }}:transport);
  const [lesson,setLesson]=useState<{topic:PilotFullTopic;value:Lesson}>();
  const [detail,setDetail]=useState<CompletedLocation>();
  const [pending,setPending]=useState(false);
  const [error,setError]=useState('');
  const session=quiz.session;
  const running=Boolean(session&&!session.finished);
  const screen=detail?'answers':running?'quiz':session?.finished?'results':lesson?'lesson':'overview';
  const answered=session?Object.keys(session.answers).length:0;
  const total=session?.questions.length??0;
  useLayoutEffect(()=>onScreen(screen),[screen,onScreen]);
  const reviewProgress=webTheoryQuery?lesson?.value.progress:undefined;
  const progressAnswered=(reviewProgress?.before??0)+answered;
  const progressTotal=reviewProgress?.total??total;
  useLayoutEffect(()=>{onProgress(running?{answered:progressAnswered,total:progressTotal}:undefined);},
    [running,progressAnswered,progressTotal,onProgress]);
  useEffect(()=>()=>{onProgress(undefined);onScreen('overview');},[onProgress,onScreen]);

  async function act(work:()=>Promise<void>){
    if(pending||quiz.starting)return;
    setPending(true);setError('');
    try{await work();}catch(reason){setError((reason as Error).message);}
    finally{setPending(false);}
  }
  async function openQuiz(topic:PilotFullTopic,review?:Lesson){
    const step=review?`review/${review.plan}`:'open';
    const heading={code:topic.code,id:0,title:topic.title,question_count:topic.total};
    const starting=await quiz.start(heading,'all',[],'all',undefined,'standard',undefined,
      {source:review?'adaptive':'topic',scrollY:0},async signal=>{
        const data=await personal<OpenRun>(`/api/account${base}/topics/${topic.code}/${step}`,{method:'POST',signal});
        if(!data.run)throw Error('Це проходження вже завершено. Оновіть сторінку дослідження.');
        return data.run;
      });
    if(starting){
      setLesson(review?{topic,value:review}:undefined);
      window.scrollTo(0,0);
    }
  }
  async function openRepeat(topic:PilotFullTopic){
    const {lesson:next}=await accountCall<OpenRun>(`${base}/topics/${topic.code}/repeat${webTheoryQuery}`,'POST');
    if(!next){
      await onReload();
      quiz.clear();setLesson(undefined);
    }else if(hasReviewMaterial(next)){
      quiz.clear();setLesson({topic,value:next});
      window.scrollTo(0,0);
    }else{
      await openQuiz(topic,next);
    }
  }
  function home(){
    setDetail(undefined);setLesson(undefined);setCompletion(undefined);quiz.clear();
    void act(onReload);
  }
  function rule(section:number,locator:string){
    const target=new URL(location.href);
    target.hash=ruleLink(section,locator);
    window.open(target.href,'_blank','noopener');
  }
  if(detail)return <CompletedPractice route={detail} onRoute={next=>setDetail(next.id?next:undefined)}
    onHome={home} onBackToOriginal={()=>setDetail(undefined)} onOpenRule={rule} runPath={runPath}/>;
  if(session?.finished&&lesson&&webReview){
    const topicResult=completion?.runId===session.runId?completion.result:undefined;
    const inspect=(runId:string)=>setDetail({id:runId,review:true});
    const message=error||quiz.error;
    if(topicResult)return <Results session={session} summary={topicResult} heading="Повторення теми завершено"
      starting={pending} error={message} returnLabel="До дослідження" onBack={home} onTopics={home}
      onReview={topicResult.stages.length===1?()=>inspect(topicResult.stages[0].run_id):undefined}
      reviewActions={topicResult.stages.length>1&&<details className="pilot-result-review">
        <summary>Розбір запитань</summary>
        <ul>{topicResult.stages.map((stage,index)=><li key={stage.run_id}>
          <button className="text-button" onClick={()=>inspect(stage.run_id)}>
            Блок {index+1} · {stage.correct} із {stage.total} правильних
          </button>
        </li>)}</ul>
      </details>}/>;
    const correct=Object.values(session.answers).filter(answer=>answer.is_correct).length;
    return <section className="pilot-card pilot-block-result" data-screen="results">
      <h1>Блок завершено</h1>
      <p><strong>{correct} із {total}</strong> правильних · Усе повторення теми: {progressAnswered} із {progressTotal}</p>
      <div className="pilot-buttons">
        <button className="button primary" disabled={pending||quiz.starting} onClick={()=>void act(()=>openRepeat(lesson.topic))}>
          Продовжити повторення
        </button>
        <button className="button secondary" disabled={pending||quiz.starting} onClick={()=>inspect(session.runId)}>
          Розбір запитань
        </button>
      </div>
      {message&&<Notice>{message}</Notice>}
    </section>;
  }
  if(session?.finished)return <Results session={session} starting={pending} error={error||quiz.error}
    returnLabel={lesson?'До повторення теми':'До дослідження'} onBack={home}
    onTopics={lesson?()=>void act(()=>openRepeat(lesson.topic)):home}
    onReview={()=>setDetail({id:session.runId,review:true})}/>;
  if(session)return <Quiz key={session.runId} session={session} pending={quiz.pending} error={quiz.error}
    onAnswer={quiz.answer} onGo={quiz.go} onFinish={quiz.finish} onResults={()=>window.scrollTo(0,0)}
    homeExitRequested={exitRequested} onContinue={onCancelExit} onLeave={()=>{if(!onExit())home();}}
    onBookmark={()=>void quiz.bookmark()} bookmarkPending={quiz.bookmarkPending}
    autoAdvance={autoAdvance} soundEnabled={soundEnabled} requireAll onOpenRule={rule}/>;
  if(lesson)return <div className="review-page"><BackLink onBack={home}/>
    <ReviewLesson block={lesson.value.current} progress={lesson.value.progress} demo={false} inSection pilotProgress starting={pending}
      error={error||quiz.error} onBackToPlan={home}
      onStart={()=>void act(()=>openQuiz(lesson.topic,lesson.value))}/>
  </div>;

  const completed=topics.filter(topic=>topic.baseline_at).length;
  const reviewed=topics.filter(topic=>topic.reviewed_at).length;
  const displayedTopics=[...topics].sort((a,b)=>a.code.localeCompare(b.code,'uk',{numeric:true}));
  const busy=pending||quiz.starting;
  return <>
    <section className="pilot-card">
      <h2>Ваш прогрес</h2>
      <p>Теми — {completed} із {topics.length} · Повторення — {reviewed} із {topics.length}</p>
    </section>
    {(error||quiz.error)&&<Notice>{error||quiz.error}</Notice>}
    <section className="pilot-card pilot-full-section">
      <h2>Проходження призначених тем</h2>
      {displayedTopics.map(topic=><div key={topic.code} className="pilot-full-row">
        <strong>{topic.code} · {topic.title}</strong>
        <span>{topic.answered} із {topic.total} запитань · {topic.baseline_at?'Завершено':topic.baseline_run?'Розпочато':'Ще не пройдено'}</span>
        <progress max={topic.total||1} value={topic.answered} aria-label={`Прогрес теми ${topic.code}`}/>
        {!topic.baseline_at&&<button className="button primary" disabled={busy||!topic.total}
          onClick={()=>void act(()=>openQuiz(topic))}>{topic.baseline_run?'Продовжити тему':'Пройти тему'}</button>}
      </div>)}
    </section>
    <section className="pilot-card pilot-full-section">
      <h2>Повторення матеріалу</h2>
      {!topics.some(topic=>topic.review_available)?<p>Повторення стане доступним після завершення всіх трьох тем.</p>:
        displayedTopics.map(topic=><div key={topic.code} className="pilot-full-row">
          <strong>{topic.code} · {topic.title}</strong>
          {topic.review_total!==undefined&&<span>Усе повторення теми: {topic.review_answered??0} із {topic.review_total} запитань</span>}
          {topic.reviewed_at?<span>Повторення завершено</span>:<button className="button primary" disabled={busy}
            onClick={()=>void act(()=>openRepeat(topic))}>{topic.review_total?'Продовжити повторення':'Почати повторення'}</button>}
        </div>)}
    </section>
  </>;
}
