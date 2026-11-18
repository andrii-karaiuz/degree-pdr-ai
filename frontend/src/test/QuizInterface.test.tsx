import { fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { QuestionCarousel } from '../components/QuestionCarousel';
import { ExitTestDialog } from '../components/ExitTestDialog';
import { Results } from '../components/Results';
import type { AnswerResult, Question, Session } from '../types';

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
