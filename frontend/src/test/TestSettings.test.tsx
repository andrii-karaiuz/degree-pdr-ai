import { fireEvent, render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { TestSettings, questionCount } from '../components/TestSettings';

it('clamps arbitrary counts and the all preset to the current available total', () => {
  expect(questionCount(357, 5)).toBe(5); expect(questionCount('all', 79)).toBe(79);
  expect(questionCount(0, 79)).toBe(1); expect(questionCount(12.9, 79)).toBe(12);
});
it('marks only the chosen preset and recalculates quantity when availability changes', () => {
  const onSize = vi.fn(); const props = { topic: { id: 1, code: '99', title: 'Synthetic topic', question_count: 3 }, size: 20 as const, starting: false, error: '', onSize, onStart: vi.fn(), onBack: vi.fn() };
  const { rerender } = render(<TestSettings {...props} />);
  expect(screen.getByRole('slider')).toHaveValue('3');
  expect(screen.getByRole('button', { name: '20' })).toHaveAttribute('aria-pressed', 'true');
  expect(screen.getByRole('button', { name: '10' })).toHaveAttribute('aria-pressed', 'false');
  expect(screen.getByRole('button', { name: 'Усі' })).toHaveAttribute('aria-pressed', 'false');
  fireEvent.change(screen.getByRole('slider'), { target: { value: '2' } }); expect(onSize).toHaveBeenCalledWith(2);
  rerender(<TestSettings {...props} topic={{ ...props.topic, question_count: 1 }} />); expect(screen.getByRole('slider')).toHaveValue('1'); expect(screen.getByRole('slider')).toHaveAttribute('max', '1');
});
