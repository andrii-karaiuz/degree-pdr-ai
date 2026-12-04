import { fireEvent, render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { QuestionCard } from '../components/QuestionCard';
import type { Question } from '../types';

const q: Question = { id: 1, topic_id: 1, source_key: '99:1', body: 'Synthetic image fixture', options: [{ ordinal: 1, body: 'Synthetic A' }, { ordinal: 2, body: 'Synthetic B' }], images: [{ id: 5, ordinal: 1, url: '/api/images/5' }] };
it('waits for complete images, handles a broken image, and retries before enabling answers', () => {
  const answer = vi.fn(); render(<QuestionCard question={q} pending={null} onAnswer={answer} />);
  expect(screen.getByRole('button', { name: /Synthetic A/ })).toBeDisabled(); fireEvent.error(screen.getByRole('img')); expect(screen.getByRole('alert')).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: /Спробувати ще раз/ })); fireEvent.load(screen.getByRole('img'));
  expect(screen.getByRole('button', { name: /Synthetic A/ })).toBeEnabled(); fireEvent.click(screen.getByRole('button', { name: /Synthetic A/ })); expect(answer).toHaveBeenCalledOnce();
  expect(document.querySelector('.correct')).not.toBeInTheDocument();
});

it('shows the stable question number as text above the heading',()=>{
  render(<QuestionCard question={{...q,id:315,source_key:'8.2:7'}} pending={null} onAnswer={vi.fn()}/>);
  const number=screen.getByText('№ 8.2:7');
  expect(number).toBeVisible();
  expect(number.closest('button, a, [tabindex]')).toBeNull();
  expect(number.parentElement?.nextElementSibling).toBe(screen.getByRole('heading',{name:q.body}));
  expect(screen.queryByRole('button',{name:/Скопіювати/})).toBeNull();
});
