import { expect, it } from 'vitest';
import { randomPool } from '../random';
import type { Topic } from '../types';

it('aggregates the disjoint, category-filtered topic counts without making up history', () => {
  const topic: Topic = { id: 1, code: '99', title: 'Synthetic', question_count: 30, filter_counts: { all: 30, new: 24, mistakes: 4, correct: 3, saved: 1 } };
  const result = randomPool([topic, { ...topic, id: 2, question_count: 30 }]);
  expect(result.id).toBe(0); expect(result.code).toBe(''); expect(result.question_count).toBe(60);
  expect(result.filter_counts).toEqual({ all: 60, new: 48, mistakes: 8, correct: 6, saved: 2 });
  expect(randomPool([{ ...topic, filter_counts: undefined }]).filter_counts).toBeUndefined();
  expect(randomPool([]).question_count).toBe(0);
});
