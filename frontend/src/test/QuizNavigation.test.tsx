import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { useState } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { Layout } from '../components/Layout';
import { Quiz } from '../components/Quiz';
import { DEFAULT_PREFERENCES } from '../preferences';
import type { AnswerResult, Session } from '../types';

vi.mock('../components/ExplanationPanel',()=>({ExplanationPanel:()=> <aside>Текст пояснення</aside>}));
vi.mock('../hooks/useQuizBackGuard',()=>({useQuizBackGuard:()=>async()=>{}}));
const tracking=vi.hoisted(()=>({move:vi.fn(),completed:vi.fn(),answerStarted:vi.fn(),onZoom:vi.fn(),flush:vi.fn(),action:vi.fn()}));
vi.mock('../hooks/useSessionInteractions',()=>({useSessionInteractions:()=>tracking,InteractionStatus:()=>null}));

const questions=[1,2,3].map(id=>({id,body:`Запитання ${id}?`,topic_id:1,source_key:`1:${id}`,
  options:[{ordinal:1,body:'Варіант А'},{ordinal:2,body:'Варіант Б'}],images:[]}));
const next=()=>screen.getByRole('button',{name:'Далі'});
const pick=(position:number)=>fireEvent.click(screen.getByRole('button',{name:`Перейти до запитання ${position}`}));
const counter=()=>screen.getByLabelText('Поточне запитання');
const amount=()=>screen.getByRole('progressbar',{name:'Прогрес тесту'});
const answerButton=()=>screen.getByRole('button',{name:/Варіант А/});
const wait=async(ms=1000)=>act(async()=>{await vi.advanceTimersByTimeAsync(ms);});

function setup(autoAdvance=true,start=0,previous:Record<number,AnswerResult>={}){
  const request=vi.fn(),go=vi.fn(),finish=vi.fn(async()=>true),result=vi.fn();
  let resolve:((accepted:boolean)=>void)|undefined;
  function Run(){
    const [index,setIndex]=useState(start),[answers,setAnswers]=useState(previous),[pending,setPending]=useState<number|null>(null);
    const [error,setError]=useState('');
    const session:Session={index,answers,questions,runId:'run',topic:{id:1,code:'1',title:'Тема',question_count:3},
      startedAt:0,finished:false,runType:'standard',categories:['B'],filter:'all',size:'all'};
    return <Layout tab="Тести" onTab={()=>{}} onHome={()=>{}} onAccount={()=>{}}
      testProgress={{answered:Object.keys(answers).length,total:questions.length}}>
      <Quiz session={session} pending={pending} error={error} autoAdvance={autoAdvance}
        onAnswer={async ordinal=>{
          request(ordinal);setPending(ordinal);setError('');
          const accepted=await new Promise<boolean>(done=>{resolve=done;});
          setPending(null);
          if(!accepted){setError('Мережа недоступна');return;}
          const recorded={question_id:questions[index].id,selected_ordinal:ordinal,is_correct:index!==0,
            correct_ordinal:index===0?2:1,history_saved:true};
          setAnswers(state=>({...state,[recorded.question_id]:recorded}));
          return recorded;
        }} onGo={value=>{go(value);setIndex(value);}} onFinish={finish} onResults={result}
        bookmarkPending={false} onBookmark={()=>{}} onLeave={()=>{}}/>
    </Layout>;
  }
  const {unmount}=render(<Run/>);
  return {request,go,finish,result,unmount,ack:async(accepted=true)=>act(async()=>resolve?.(accepted))};
}

beforeEach(()=>{vi.useFakeTimers();vi.clearAllMocks();});
afterEach(()=>{cleanup();vi.useRealTimers();});

describe('confirmed test progress',()=>{
  it.each([0,1,35,79])('fills the header for %i of 79 answers',answered=>{
    render(<Layout tab="Тести" onTab={()=>{}} onHome={()=>{}} onAccount={()=>{}} testProgress={{answered,total:79}}>Тест</Layout>);
    expect(amount()).toHaveAttribute('aria-valuetext',`${answered} із 79`);
    expect(Number.parseFloat(amount().firstElementChild!.getAttribute('style')!.split(':')[1])).toBeCloseTo(answered/79*100);
  });

  it('counts only saved answers, including incorrect ones, independently of position',async()=>{
    const {ack}=setup(false);
    expect(amount()).toHaveAttribute('aria-valuenow','0');
    fireEvent.click(answerButton());
    expect(amount()).toHaveAttribute('aria-valuenow','0');
    expect(next()).toBeDisabled();
    await ack();
    expect(amount()).toHaveAttribute('aria-valuenow','1');
    expect(next()).toBeEnabled();
    fireEvent.click(next());
    expect(counter()).toHaveTextContent('2 / 3');
    fireEvent.click(answerButton());
    await ack();
    expect(amount()).toHaveAttribute('aria-valuenow','2');
    pick(3);pick(1);
    expect(amount()).toHaveAttribute('aria-valuenow','2');
    expect(document.querySelector('.progress-card')).toBeNull();
  });
});

describe('answer and navigation',()=>{
  it('keeps the answered question open with the default preference until Next is pressed',async()=>{
    const {ack,go}=setup(DEFAULT_PREFERENCES.auto_advance);
    fireEvent.click(answerButton());
    await ack();
    await wait(3000);
    expect(counter()).toHaveTextContent('1 / 3');
    expect(go).not.toHaveBeenCalled();
    fireEvent.click(next());
    expect(counter()).toHaveTextContent('2 / 3');
  });

  it('locks throughout a slow save and automatic transition, then allows manual movement from a previous answer',async()=>{
    const {ack,go,request}=setup();
    act(()=>{const answer=answerButton();fireEvent.click(answer);fireEvent.click(answer);});
    await wait(3000);
    expect(request).toHaveBeenCalledTimes(1);
    expect(counter()).toHaveTextContent('1 / 3');
    expect(next()).toBeDisabled();
    await ack();
    expect(next()).toBeDisabled();
    fireEvent.click(next(),{detail:1});
    await wait(900);
    expect(counter()).toHaveTextContent('2 / 3');
    fireEvent.click(next(),{detail:1});
    expect(go).toHaveBeenCalledTimes(1);
    expect(tracking.move).not.toHaveBeenCalled();
    pick(1);
    expect(next()).toBeEnabled();
    fireEvent.click(next());
    expect(counter()).toHaveTextContent('2 / 3');
    expect(tracking.move.mock.calls).toEqual([[1],[2]]);
  });

  it('cancels the timer while the explanation is open and leaves the next action manual',async()=>{
    const {ack,go}=setup();
    fireEvent.click(answerButton());
    await ack();
    const explanation=screen.getByRole('button',{name:'Пояснення'});
    fireEvent.click(explanation);
    await wait(2000);
    expect(screen.getByText('Текст пояснення')).toBeVisible();
    expect(go).not.toHaveBeenCalled();
    fireEvent.click(explanation);
    expect(next()).toBeEnabled();
    fireEvent.click(next());
    expect(go).toHaveBeenCalledOnce();
  });

  it('cancels on opening the exit dialog and never restarts it when the dialog closes',async()=>{
    const {ack,go,finish}=setup();
    fireEvent.click(answerButton());
    await ack();
    fireEvent.click(screen.getByRole('button',{name:'Завершити тест'}));
    expect(screen.getByRole('dialog')).toBeVisible();
    await wait(1800);
    expect(go).not.toHaveBeenCalled();
    expect(finish).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button',{name:'Продовжити тест'}));
    expect(next()).toBeEnabled();
    await wait(1000);
    expect(counter()).toHaveTextContent('1 / 3');
  });

  it('drops a scheduled move on leaving the screen',async()=>{
    const {ack,go,unmount}=setup();
    fireEvent.click(answerButton());
    await ack();
    expect(next()).toBeDisabled();
    unmount();
    await wait(1500);
    expect(go).not.toHaveBeenCalled();
  });

  it('cancels when selecting another position and prevents double navigation across rerenders',async()=>{
    const {ack,go,request}=setup();
    fireEvent.click(answerButton());
    await ack();
    pick(2);
    await wait();
    expect(counter()).toHaveTextContent('2 / 3');
    pick(1);
    fireEvent.click(next(),{detail:1});
    fireEvent.click(next(),{detail:1});
    fireEvent.click(answerButton(),{detail:2});
    fireEvent.click(answerButton(),{detail:1});
    expect(counter()).toHaveTextContent('2 / 3');
    expect(go.mock.calls).toEqual([[1],[0],[1]]);
    expect(request).toHaveBeenCalledOnce();
    expect(fireEvent.keyDown(next(),{key:'Enter',repeat:true})).toBe(false);
    expect(fireEvent.keyDown(next(),{key:' ',repeat:true})).toBe(false);
  });

  it('keeps the question retryable after a network error and finishes once after the last confirmed answer',async()=>{
    const already=(id:number)=>({question_id:id,selected_ordinal:1,correct_ordinal:1,is_correct:true,history_saved:true});
    const {ack,request,finish,result}=setup(true,2,{1:already(1),2:already(2)});
    fireEvent.click(answerButton());
    await ack(false);await wait();
    expect(screen.getByText('Мережа недоступна',{selector:'div'})).toBeVisible();
    expect(amount()).toHaveAttribute('aria-valuenow','2');
    expect(finish).not.toHaveBeenCalled();
    fireEvent.click(answerButton());
    await ack();
    expect(amount()).toHaveAttribute('aria-valuenow','3');
    expect(next()).toBeDisabled();
    await wait();
    expect(request).toHaveBeenCalledTimes(2);
    expect(finish).toHaveBeenCalledOnce();
    expect(result).toHaveBeenCalledOnce();
  });
});
