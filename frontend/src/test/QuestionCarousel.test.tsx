import { fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { QuestionCarousel } from '../components/QuestionCarousel';
import type { AnswerResult, Question } from '../types';

const questions: Question[] = Array.from({ length: 100 }, (_, i) => ({ id: i + 1, topic_id: 0, source_key: `fixture:${i + 1}`, body: 'Carousel fixture', options: [], images: [] }));
afterEach(() => vi.unstubAllGlobals());

function fixture(width: number, step: number, buttonWidth: number) {
  const props = { questions, answers: {} as Record<number, AnswerResult>, disabled: false, onGo: vi.fn() };
  const view = render(<QuestionCarousel {...props} index={0} />);
  const rail = screen.getByRole('navigation');
  Object.defineProperties(rail, { clientWidth: { value: width }, scrollWidth: { value: step * 99 + buttonWidth } });
  rail.querySelectorAll('button').forEach((button, i) => Object.defineProperties(button, { offsetLeft: { value: i * step }, offsetWidth: { value: buttonWidth } }));
  const scroll = vi.fn((options: ScrollToOptions) => { rail.scrollLeft = options.left!; });
  Object.defineProperty(rail, 'scrollTo', { configurable: true, value: scroll });
  return { rail, scroll, go: (index: number) => view.rerender(<QuestionCarousel {...props} index={index} />), view, props };
}

it('keeps early questions at the beginning, then follows visible numbers past the midpoint in both directions', () => {
  const f = fixture(1000, 56, 46);
  f.go(7); expect(f.scroll).not.toHaveBeenCalled();
  f.go(12); expect(f.scroll).toHaveBeenLastCalledWith({ left: 195, behavior: 'smooth' });
  f.go(19); expect(f.rail.scrollLeft).toBe(587);
  f.go(12); expect(f.rail.scrollLeft).toBe(195);
  f.go(4); expect(f.rail.scrollLeft).toBe(0);
});

it.each([[288, 52, 43], [358, 52, 43], [672, 56, 46], [1100, 56, 46]])('uses the measured %ipx rail and clamps the first and last numbers', (width, step, buttonWidth) => {
  const f = fixture(width, step, buttonWidth);
  f.go(49); expect(f.rail.scrollLeft).toBe(49 * step + buttonWidth / 2 - width / 2);
  f.go(98); expect(f.rail.scrollLeft).toBe(99 * step + buttonWidth - width);
  f.go(99); expect(f.rail.scrollLeft).toBe(99 * step + buttonWidth - width);
  f.go(0); expect(f.rail.scrollLeft).toBe(0);
});

it('leaves a manual scroll alone across answer renders and resumes only when the active index changes', () => {
  const f = fixture(358, 52, 43);
  f.go(12); f.scroll.mockClear();
  f.rail.scrollLeft = 2000; fireEvent.scroll(f.rail);
  const answer: AnswerResult = { question_id: 13, selected_ordinal: 1, is_correct: true, correct_ordinal: 1, correct_answer: { ordinal: 1, body: 'Fixture' }, history_saved: true };
  f.view.rerender(<QuestionCarousel {...f.props} answers={{ 13: answer }} index={12} />);
  expect(f.scroll).not.toHaveBeenCalled(); expect(f.rail.scrollLeft).toBe(2000);
  f.go(49); expect(f.scroll).toHaveBeenCalledOnce(); expect(f.rail.scrollLeft).toBe(2390.5);
});

it('respects reduced motion and avoids restarting an already centred scroll', () => {
  vi.stubGlobal('matchMedia', vi.fn(() => ({ matches: true })));
  const f = fixture(358, 52, 43);
  f.go(12); expect(f.scroll).toHaveBeenLastCalledWith({ left: 466.5, behavior: 'auto' });
  f.scroll.mockClear(); f.rail.scrollLeft = 13 * 52 + 43 / 2 - 358 / 2;
  f.go(13); expect(f.scroll).not.toHaveBeenCalled();
});
