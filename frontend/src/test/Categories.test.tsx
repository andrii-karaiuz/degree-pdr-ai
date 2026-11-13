import { act, renderHook } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { CATEGORY_STORAGE_KEY, normalizeCategories, useCategories } from '../hooks/useCategories';
import { fetchQuestions, submitAnswer } from '../api';
import type { Question } from '../types';

beforeEach(() => localStorage.clear());
it('normalizes persisted codes without inventing or accepting unknown categories', () => {
  expect(normalizeCategories(['T', 'B', 'B', 'A1'])).toEqual(['A1', 'B', 'T']);
  for (const invalid of [['Z'], ['b'], ['A2'], [null], 'B', {}]) expect(() => normalizeCategories(invalid)).toThrow();
});
it('starts with common questions and restores selection after remount', () => {
  const first = renderHook(() => useCategories()); expect(first.result.current.categories).toEqual([]);
  act(() => first.result.current.save(['B', 'D'])); first.unmount();
  const second = renderHook(() => useCategories()); expect(second.result.current.categories).toEqual(['B', 'D']);
});
it('reports malformed storage and unavailable persistent storage honestly', () => {
  localStorage.setItem(CATEGORY_STORAGE_KEY, '{bad');
  const { result } = renderHook(() => useCategories()); expect(result.current.categories).toEqual([]); expect(result.current.storageWarning).toContain('прочитати');
  vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw Error('Blocked'); });
  act(() => result.current.save(['T'])); expect(result.current.categories).toEqual(['T']); expect(result.current.storageWarning).toContain('лише до цієї сторінки');
});
it('keeps the same category union on every page and submits its filter separately from the answer', async () => {
  const q = (id: number): Question => ({ id, topic_id: 2, source_key: `99:${id}`, body: 'Synthetic', options: [{ ordinal: 1, body: 'A' }, { ordinal: 2, body: 'B' }], images: [] });
  vi.stubGlobal('fetch', vi.fn(async (url, init) => {
    if (String(url) === '/api/session') return { ok: true, json: async () => ({ csrf_token: 'fixture' }) } as Response;
    const parsed = new URL(String(url), 'http://localhost'); expect(parsed.searchParams.getAll('categories')).toEqual(['B', 'D']);
    const payload = init?.method === 'POST' ? { question_id: 1, selected_ordinal: 1, correct_ordinal: 1 } : { items: [q(Number(parsed.searchParams.get('page')))], total: 2, total_pages: 2 };
    return { ok: true, json: async () => payload } as Response;
  }));
  expect(await fetchQuestions({ id: 2, code: '99', title: 'Synthetic', question_count: 2 }, 'all', undefined, ['B', 'D', 'B'])).toHaveLength(2);
  await submitAnswer(q(1), 1, 50, ['B', 'D'], 'run-id', 'attempt-id');
  expect(JSON.parse(vi.mocked(fetch).mock.calls.find(([, init]) => init?.method === 'POST')![1]!.body as string)).toEqual({ question_id: 1, selected_ordinal: 1, elapsed_ms: 50, run_id: 'run-id', attempt_id: 'attempt-id' });
});
