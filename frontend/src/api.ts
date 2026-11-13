import type { AnswerResult, CategoryCode, CategorySummary, Question, QuestionFilter, QuestionPage, ServerRun, TestSize, Topic } from './types';

export class ApiError extends Error { constructor(message: string, public status = 0) { super(message); } }
async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  let response: Response;
  try { response = await fetch(path, { credentials: 'same-origin', ...options, headers: { ...options.headers, ...(options.body ? { 'Content-Type': 'application/json' } : {}) } }); }
  catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') throw error;
    throw new ApiError('Не вдалося з’єднатися із сервером. Перевірте підключення та спробуйте ще раз.');
  }
  if (!response.ok) {
    if (response.status === 409) { const data = await response.json(); throw new ApiError(data.detail || 'Налаштування тесту змінилися. Спробуйте ще раз.', 409); }
    if (response.status === 503) throw new ApiError('Сервіс тимчасово недоступний. Спробуйте ще раз трохи пізніше.');
    throw new ApiError('Не вдалося отримати дані. Спробуйте ще раз.', response.status);
  }
  return response.json() as Promise<T>;
}
export function categoryQuery(categories: readonly CategoryCode[] = []) {
  const params = new URLSearchParams(); [...new Set(categories)].forEach(code => params.append('categories', code)); return params.toString();
}
function filtered(path: string, categories: readonly CategoryCode[]) { const query = categoryQuery(categories); return query ? `${path}${path.includes('?') ? '&' : '?'}${query}` : path; }
export const fetchCategories = (signal?: AbortSignal) => request<CategorySummary[]>('/api/categories', { signal });
export const fetchTopics = (signal?: AbortSignal, categories: readonly CategoryCode[] = []) => request<Topic[]>(filtered('/api/topics', categories), { signal });

let anonymousSession: Promise<{ csrf_token: string }> | null = null;
export function resetAnonymousSession() { anonymousSession = null; }
export function ensureSession() {
  if (!anonymousSession) anonymousSession = request<{ csrf_token: string }>('/api/session').catch(error => { anonymousSession = null; throw error; });
  return anonymousSession;
}
async function personal<T>(path: string, options: RequestInit = {}, retry = true): Promise<T> {
  const identity = await ensureSession();
  try { return await request<T>(path, { ...options, headers: { ...options.headers, ...(options.method && options.method !== 'GET' ? { 'X-CSRF-Token': identity.csrf_token } : {}) } }); }
  catch (error) { if (retry && error instanceof ApiError && error.status === 401) { resetAnonymousSession(); return personal<T>(path, options, false); } throw error; }
}
export const fetchPersonalTopics = (signal?: AbortSignal, categories: readonly CategoryCode[] = []) => personal<Topic[]>(filtered('/api/me/topics', categories), { signal });
export const fetchPersonalQuestions = (filter: QuestionFilter, categories: readonly CategoryCode[], topicId: number | null, page = 1, signal?: AbortSignal) => personal<QuestionPage>(filtered(`/api/me/questions?selection_filter=${filter}&page=${page}&page_size=20${topicId ? `&topic_id=${topicId}` : ''}`, categories), { signal });
export function createRun(topic: Topic, size: TestSize, categories: CategoryCode[], filter: QuestionFilter, requestId: string, signal?: AbortSignal, questionIds?: number[]) {
  return personal<ServerRun>('/api/runs', { method: 'POST', signal, body: JSON.stringify({ request_id: requestId, topic_id: questionIds || topic.id < 1 ? null : topic.id, question_ids: questionIds || null, size: size === 'all' ? topic.question_count : Math.min(Number(size), topic.question_count), categories, selection_filter: filter, mode: 'practice' }) });
}
export const finishRun = (id: string) => personal<{ finished: boolean }>(`/api/runs/${id}/finish`, { method: 'POST' });
export const fetchRun = (id: string) => personal<ServerRun>(`/api/runs/${id}`);
export const setBookmark = (questionId: number, saved: boolean, categories: readonly CategoryCode[]) => personal<{ question_id: number; bookmarked: boolean }>(filtered(`/api/bookmarks/${questionId}`, categories), { method: saved ? 'PUT' : 'DELETE' });

export async function fetchQuestions(topic: Topic, size: TestSize, signal?: AbortSignal, categories: readonly CategoryCode[] = []): Promise<Question[]> {
  let target = size === 'all' ? topic.question_count : Math.min(Number(size), topic.question_count);
  const questions: Question[] = [];
  for (let page = 1; questions.length < target; page++) {
    const result = await request<QuestionPage>(filtered(`/api/questions?topic_id=${topic.id}&page=${page}&page_size=100`, categories), { signal });
    target = Math.min(target, result.total);
    if (!result.items.length) break;
    questions.push(...result.items);
    if (page >= result.total_pages) break;
  }
  const selected = questions.slice(0, target);
  if (!selected.length || selected.length !== target || new Set(selected.map(q => q.id)).size !== target || selected.some(q => q.topic_id !== topic.id)) {
    throw new ApiError('Не вдалося підготувати повний тест. Оновіть список тем і спробуйте ще раз.');
  }
  return selected;
}

export async function submitAnswer(question: Question, ordinal: number, elapsed: number, categories: readonly CategoryCode[], runId: string, attemptId: string): Promise<AnswerResult> {
  const answer = await personal<AnswerResult>(filtered('/api/answers', categories), { method: 'POST', body: JSON.stringify({ run_id: runId, attempt_id: attemptId, question_id: question.id, selected_ordinal: ordinal, elapsed_ms: Math.min(86_400_000, Math.max(0, Math.round(elapsed))) }) });
  if (answer.question_id !== question.id || answer.selected_ordinal !== ordinal || !question.options.some(o => o.ordinal === answer.correct_ordinal)) {
    throw new ApiError('Відповідь сервера не відповідає запитанню. Спробуйте ще раз.');
  }
  return answer;
}

export function safeImageUrl(url: string) { return /^\/api\/images\/[1-9]\d*$/.test(url) ? url : ''; }
