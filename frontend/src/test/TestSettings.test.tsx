import { fireEvent, render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { TestSettings, questionCount } from '../components/TestSettings';

it('clamps arbitrary counts and the all preset to the current available total', () => {
  expect(questionCount(357, 5)).toBe(5); expect(questionCount('all', 79)).toBe(79);
  expect(questionCount(0, 79)).toBe(1); expect(questionCount(12.9, 79)).toBe(12);
});
it.each([5, 8, 16, 20, 36])('shows only available presets for %i questions', maximum => {
  const onSize = vi.fn();
  const props = { topic: { id: 1, code: '99', title: 'Synthetic topic', question_count: maximum }, size: 20, starting: false, error: '', onSize, onStart: vi.fn(), onBack: vi.fn() };
  const { rerender } = render(<TestSettings {...props} />);
  expect(screen.getByRole('slider')).toHaveValue(String(Math.min(20, maximum)));
  const all = screen.getByRole('button', { name: 'Усі' });
  expect(all).toHaveTextContent(/^Усі$/);
  expect(all).toHaveAttribute('aria-pressed', String(maximum < 20));
  for (const choice of ['10','20']) {
    const button = screen.queryByRole('button', { name: choice });
    if (Number(choice) <= maximum) expect(button).toHaveAttribute('aria-pressed', String(choice === '20'));
    else expect(button).not.toBeInTheDocument();
  }
  fireEvent.change(screen.getByRole('slider'), { target: { value: '2' } });
  expect(onSize).toHaveBeenCalledWith(2);
  rerender(<TestSettings {...props} size={2} />);
  expect(screen.queryByRole('button', { pressed: true })).not.toBeInTheDocument();
  rerender(<TestSettings {...props} size="all" />);
  expect(screen.getByRole('slider')).toHaveValue(String(maximum));
  expect(all).toHaveAttribute('aria-pressed', 'true');
});
