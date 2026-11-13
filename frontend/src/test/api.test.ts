import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fetchQuestions, fetchTopics, safeImageUrl, submitAnswer } from '../api';
import type { Question, Topic } from '../types';

const topic: Topic = { id: 5, code: '99', title: 'Synthetic API fixture', question_count: 205 };
const question = (id: number): Question => ({ id, topic_id: 5, source_key: `99:${id}`, body: 'Synthetic fixture', options: [{ ordinal: 1, body: 'A' }, { ordinal: 2, body: 'B' }], images: [] });
function response(value: unknown, status = 200) { return { ok: status === 200, status, json: async () => value } as Response; }
beforeEach(() => vi.stubGlobal('fetch', vi.fn()));

describe('real API client contract', () => {
  it('loads all pages without presuming a maximum of 100 questions', async () => {
    vi.mocked(fetch).mockImplementation(async url => {
      const page = Number(new URL(String(url), 'http://localhost').searchParams.get('page'));
      return response({ items: Array.from({ length: page === 3 ? 5 : 100 }, (_, i) => question((page - 1) * 100 + i + 1)), total: 205, total_pages: 3 });
    });
    const data = await fetchQuestions(topic, 'all'); expect(data).toHaveLength(205); expect(fetch).toHaveBeenCalledTimes(3); expect(data[204].id).toBe(205);
  });
  it('limits a short training session to its requested size', async () => {
    vi.mocked(fetch).mockResolvedValue(response({ items: Array.from({ length: 100 }, (_, i) => question(i + 1)), total: 205, total_pages: 3 }));
    expect(await fetchQuestions(topic, '10')).toHaveLength(10); expect(fetch).toHaveBeenCalledTimes(1);
  });
  it('refuses missing, duplicate and incorrectly associated records', async () => {
    for (const items of [[question(1), question(1)], [{ ...question(1), topic_id: 6 }], []]) {
      vi.mocked(fetch).mockResolvedValue(response({ items, total: 2, total_pages: 1 }));
      await expect(fetchQuestions({ ...topic, question_count: 2 }, 'all')).rejects.toThrow();
    }
  });
  it('sends only the chosen option and clamps elapsed time', async () => {
    const result = { question_id: 1, selected_ordinal: 2, is_correct: false, correct_ordinal: 1, correct_answer: { ordinal: 1, body: 'A' }, history_saved: false };
    vi.mocked(fetch).mockResolvedValue(response(result)); await submitAnswer(question(1), 2, 100_000_000, [], 'run-id', 'attempt-id');
    const init = vi.mocked(fetch).mock.calls.find(([, init]) => init?.method === 'POST')![1]!; expect(init.method).toBe('POST');
    expect(JSON.parse(init.body as string)).toEqual({ question_id: 1, selected_ordinal: 2, elapsed_ms: 86_400_000, run_id: 'run-id', attempt_id: 'attempt-id' });
  });
  it('does not accept a result for another question', async () => {
    vi.mocked(fetch).mockResolvedValue(response({ question_id: 9, selected_ordinal: 1, correct_ordinal: 1 }));
    await expect(submitAnswer(question(1), 1, 0, [], 'run-id', 'attempt-id')).rejects.toThrow();
  });
  it('handles unavailable backend without inventing data', async () => {
    vi.mocked(fetch).mockResolvedValue(response({}, 503)); await expect(fetchTopics()).rejects.toThrow('тимчасово');
    vi.mocked(fetch).mockRejectedValue(new TypeError('network')); await expect(fetchTopics()).rejects.toThrow('з’єднатися');
  });
  it('allows only local opaque image routes', () => {
    expect(safeImageUrl('/api/images/12')).toBe('/api/images/12');
    for (const url of ['https://example.org/image', '/database/raw/key.pdf', '/api/images/../secret', 'javascript:alert(1)']) expect(safeImageUrl(url)).toBe('');
  });
});
