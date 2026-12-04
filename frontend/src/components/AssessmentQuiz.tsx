import {BookOpen} from 'lucide-react';
import {useEffect,useRef,useState} from 'react';
import type {ReactNode} from 'react';
import type {AnswerResult,Question} from '../types';
import {useQuizBackGuard} from '../hooks/useQuizBackGuard';
import {useQuestionNavigation} from '../hooks/useQuestionNavigation';
import {QuestionCarousel} from './QuestionCarousel';
import {QuestionCard} from './QuestionCard';
import {QuizNext,QuizTopbar} from './QuizNavigation';
import {Notice} from './Shared';

export type AssessmentAnswer={question_id:number;selected_ordinal:number};

export function AssessmentQuiz({runId,title,questions,index,answers,showFeedback,pending,error,onAnswer,onNext,onLeave,
  onReady,onZoom,onOptionPoint,onExplanation,explanation,imageSource}:{
  runId:string;title:string;questions:Question[];index:number;answers:Record<number,AssessmentAnswer|AnswerResult>;
  showFeedback:boolean;pending:number|null;error:string;onAnswer:(ordinal:number)=>void;
  onNext:()=>void;onLeave:()=>void;onReady?:(id:number,ready:boolean)=>void;onZoom?:(open:boolean,mediaId?:number)=>void;
  onOptionPoint?:(ordinal:number|null)=>void;onExplanation?:(open:boolean)=>void;explanation?:ReactNode;
  imageSource?:(url:string)=>string|undefined;
}){
  const question=questions[index];
  const answer=answers[question.id];
  const result=showFeedback&&answer&&'is_correct' in answer?answer:undefined;
  const [explaining,setExplaining]=useState(false);
  const [zoom,setZoom]=useState(false);
  const leaving=useRef(false);
  const nav=useQuestionNavigation(`${runId}:${question.id}`,pending!==null||explaining||zoom);
  useEffect(()=>{if(pending===null)nav.release();},[pending]);
  const release=useQuizBackGuard(`assessment:${runId}`,()=>void leave());
  useEffect(()=>{
    setExplaining(false);setZoom(false);
    window.scrollTo({top:0,behavior:'auto'});
    document.getElementById('question-title')?.focus({preventScroll:true});
  },[question.id]);
  async function leave(){
    if(leaving.current||pending!==null)return;
    leaving.current=true;
    try{await release();onLeave();}finally{leaving.current=false;}
  }
  return <section className="quiz-screen" data-screen="pilot-question">
    <QuizTopbar position={index+1} total={questions.length} onBack={()=>void leave()}/>
    <QuestionCarousel questions={questions} index={index} answers={answers} neutral={!showFeedback} sequential disabled onGo={()=>{}}/>
    <div className="quiz-heading"><h1>{title}</h1></div>
    <QuestionCard key={question.id} question={question} result={result} pending={pending} answerLocked={!!answer}
      assessmentSelected={answer?.selected_ordinal} imageSource={imageSource}
      onAnswer={(ordinal,detail)=>{if(!answer&&pending===null&&nav.acceptAnswer(detail))onAnswer(ordinal);}}
      onReady={onReady} onZoom={(open,id)=>{setZoom(open);onZoom?.(open,id);}} onOptionPoint={onOptionPoint}/>
    {error&&<Notice>{error}</Notice>}
    <div className="question-actions">
      {showFeedback&&answer&&explanation&&<button type="button" className="button secondary" aria-expanded={explaining}
        onClick={()=>{setExplaining(!explaining);onExplanation?.(!explaining);}}><BookOpen size={18}/> Пояснення</button>}
      <QuizNext key={question.id} disabled={!answer||pending!==null||zoom||explaining} label={index+1===questions.length?'Завершити':'Далі'}
        onClick={event=>nav.advance(event.detail,onNext)}/>
    </div>
    {explaining&&explanation}
  </section>;
}
