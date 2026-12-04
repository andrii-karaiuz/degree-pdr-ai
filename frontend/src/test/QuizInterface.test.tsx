import { fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { useState } from 'react';
import { personal } from '../api';
import { CompletedPractice } from '../components/CompletedPractice';
import type { CompletedLocation } from '../components/CompletedPractice';
import { QuestionCarousel } from '../components/QuestionCarousel';
import { ExitTestDialog } from '../components/ExitTestDialog';
import { Results } from '../components/Results';
import type { AnswerResult, Question, Session } from '../types';

vi.mock('../api',async original=>({...await original<typeof import('../api')>(),personal:vi.fn()}));

const questions: Question[] = Array.from({ length: 10 }, (_, i) => ({ id: i + 1, topic_id: 7, source_key: `99:${i + 1}`, body: `Synthetic ${i + 1}`, options: [{ ordinal: 1, body: 'A' }, { ordinal: 2, body: 'B' }], images: [] }));
const answer = (id: number, correct: boolean): AnswerResult => ({ question_id: id, selected_ordinal: correct ? 1 : 2, is_correct: correct, correct_ordinal: 1, correct_answer: { ordinal: 1, body: 'A' }, history_saved: true });
afterEach(() => vi.unstubAllGlobals());

it('marks the current, correct, incorrect and unanswered numbers and supports keyboard navigation', () => {
  const onGo = vi.fn(); render(<QuestionCarousel questions={questions} answers={{ 1: answer(1, false), 2: answer(2, true) }} index={2} disabled={false} onGo={onGo} />);
  expect(screen.getByRole('button', { name: 'Перейти до запитання 1' })).toHaveClass('wrong');
  expect(screen.getByRole('button', { name: 'Перейти до запитання 2' })).toHaveClass('correct');
  expect(screen.getByRole('button', { name: 'Перейти до запитання 3' })).toHaveClass('current');
  expect(screen.getByRole('button', { name: 'Перейти до запитання 4' })).toHaveClass('unanswered');
  fireEvent.click(screen.getByRole('button', { name: 'Перейти до запитання 1' })); expect(onGo).toHaveBeenLastCalledWith(0);
  fireEvent.keyDown(screen.getByRole('navigation'), { key: 'End' }); expect(onGo).toHaveBeenLastCalledWith(9);
  fireEvent.keyDown(screen.getByRole('navigation'), { key: 'Home' }); expect(onGo).toHaveBeenLastCalledWith(0);
});

it('scrolls only the horizontal rail to reveal an offscreen active number with reduced motion', () => {
  vi.stubGlobal('matchMedia', vi.fn(() => ({ matches: true })));
  const props = { questions, answers: {}, disabled: false, onGo: vi.fn() };
  const { rerender } = render(<QuestionCarousel {...props} index={0} />);
  const rail = screen.getByRole('navigation'); const last = screen.getByRole('button', { name: 'Перейти до запитання 10' });
  Object.defineProperties(rail, { clientWidth: { value: 200 }, scrollWidth: { value: 600 } });
  Object.defineProperties(last, { offsetLeft: { value: 500 }, offsetWidth: { value: 46 } });
  rail.scrollTo = vi.fn(); rerender(<QuestionCarousel {...props} index={9} />);
  expect(rail.scrollTo).toHaveBeenCalledWith({ left: 400, behavior: 'auto' });
});

it('offers all three exit actions and prevents completion while a write is pending', () => {
  const props = { open: true, unanswered: 8, error: '', onExit: vi.fn(), onResults: vi.fn(), onContinue: vi.fn() };
  const { rerender } = render(<ExitTestDialog {...props} blocked />);
  expect(screen.getByRole('heading', { name: 'Вийти з тесту?' })).toBeInTheDocument();
  expect(screen.getByRole('button', { name: 'Вийти' })).toBeDisabled(); expect(screen.getByRole('button', { name: 'Результати' })).toBeDisabled();
  fireEvent.click(screen.getByRole('button', { name: 'Продовжити тест' })); expect(props.onContinue).toHaveBeenCalledOnce();
  rerender(<ExitTestDialog {...props} blocked={false} error="Не вдалося зберегти" />);
  expect(screen.getByRole('alert')).toHaveTextContent('Не вдалося зберегти'); fireEvent.click(screen.getByRole('button', { name: 'Результати' })); expect(props.onResults).toHaveBeenCalledOnce();
});

it('offers saving or continuing an unfinished personal review', () => {
  const onExit=vi.fn(),onResults=vi.fn(),onContinue=vi.fn();
  const props={open:true,unanswered:2,blocked:false,error:'',onExit,onResults,onContinue};
  const {rerender}=render(<ExitTestDialog {...props} review="personal"/>);
  expect(screen.getByRole('heading',{name:'Повторення не завершено'})).toBeInTheDocument();
  expect(screen.queryByRole('button',{name:'Результати'})).toBeNull();
  fireEvent.click(screen.getByRole('button',{name:'Продовжити тест'}));
  expect(onContinue).toHaveBeenCalledOnce();
  fireEvent.click(screen.getByRole('button',{name:'Зберегти і вийти'}));
  expect(onExit).toHaveBeenCalledOnce();
  expect(onResults).not.toHaveBeenCalled();
  rerender(<ExitTestDialog {...props} unanswered={0} review="personal"/>);
  expect(screen.getByRole('button',{name:'Результати'})).toBeEnabled();
});

function session(answers: Record<number, AnswerResult>): Session { return { topic: { id: 7, code: '99', title: 'Synthetic', question_count: 10 }, questions, answers, index: 0, categories: ['B'], filter: 'all', runId: 'synthetic-run', runType: 'standard', size: 10, startedAt: 0, finished: true }; }
it('calculates success only from attempted questions and keeps skipped questions neutral', () => {
  render(<Results session={session({ 1: answer(1, true), 2: answer(2, false) })} starting={false} error="" onRestart={vi.fn()} onTopics={vi.fn()} onBack={vi.fn()} />);
  expect(document.querySelector('.result-ring strong')).toHaveTextContent('50%');
  expect(document.querySelectorAll('.result-stats strong')[1]).toHaveTextContent('1'); expect(document.querySelectorAll('.result-stats strong')[2]).toHaveTextContent('8');
});
it('shows no success percentage when no questions were attempted', () => {
  render(<Results session={session({})} starting={false} error="" onRestart={vi.fn()} onTopics={vi.fn()} onBack={vi.fn()} />);
  expect(document.querySelector('.result-ring strong')).toHaveTextContent('—'); expect(screen.queryByText('0%')).not.toBeInTheDocument();
  expect(document.querySelectorAll('.result-stats strong')[1]).toHaveTextContent('0');
});

it.each([1,2])('returns from the last of %d reviewed questions to the same results',async count=>{
  const id='completed-run';
  const reviewed=questions.slice(0,count).map(question=>({...question,correct_ordinal:1}));
  const attempts=reviewed.map(question=>answer(question.id,question.id===1));
  vi.mocked(personal).mockClear().mockResolvedValue({id,title:'Тестова тема',mode:'practice',run_type:'standard',
    question_ids:reviewed.map(question=>question.id),questions:reviewed,answers:attempts,started_at:'2026-11-30T09:00:00Z'});
  function Completed(){
    const [route,onRoute]=useState<CompletedLocation>({id,review:true});
    return <CompletedPractice route={route} onRoute={onRoute} onHome={vi.fn()}/>;
  }
  render(<Completed/>);
  expect(await screen.findByRole('heading',{name:'Розбір запитань'})).toBeVisible();
  expect(screen.getByRole('button',{name:/^Назад$/})).toBeEnabled();
  expect(screen.getByRole('button',{name:'Попереднє'})).toBeDisabled();
  if(count===2){
    expect(screen.queryByRole('button',{name:'До результатів'})).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button',{name:'Наступне'}));
    expect(screen.getByLabelText('Поточне запитання')).toHaveTextContent('2 / 2');
    expect(screen.getByRole('button',{name:'Попереднє'})).toBeEnabled();
  }
  expect(screen.queryByRole('button',{name:'Наступне'})).not.toBeInTheDocument();
  const results=screen.getByRole('button',{name:'До результатів'});
  expect(results).toHaveClass('primary');
  expect(results).toBeEnabled();
  fireEvent.click(results);
  expect(screen.getByRole('heading',{name:'Тест завершено'})).toBeVisible();
  expect(document.querySelector('.result-ring strong')).toHaveTextContent(count===1?'100%':'50%');
  expect(vi.mocked(personal)).toHaveBeenCalledExactlyOnceWith(`/api/runs/${id}/review?page=1`,expect.objectContaining({signal:expect.any(AbortSignal)}));
  expect(screen.getByRole('button',{name:'Розбір запитань'})).toHaveClass('secondary');
  expect(screen.getByRole('button',{name:'До історії тестів'})).toHaveClass('primary');
});
