import { render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { TestFormats } from '../components/TestFormats';

it('uses category-scoped server counts for personal formats', () => {
  render(<TestFormats topics={[{ id: 1, code: '99', title: 'Synthetic', question_count: 3, filter_counts: { all: 3, new: 1, mistakes: 2, correct: 1, saved: 1 } }]} onTopics={vi.fn()} onCollection={vi.fn()} />);
  expect(screen.getByText('2 запитання із помилками')).toBeInTheDocument();
  expect(screen.getByText('1 запитання')).toBeInTheDocument();
  expect(screen.getByRole('button', { name: 'Мої помилки' })).toBeInTheDocument();
});
