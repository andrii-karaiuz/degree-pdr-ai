import type { AnswerResult, CategoryCode, CategorySummary, DifficultyList, ExamAttempt, ExamHistoryItem, ExamOptions, PracticeSource, Question, QuestionFilter, QuestionPage, RunType, SearchSpec, SearchPage, ServerRun, TestSize, Topic } from './types';

export class ApiError extends Error {
  constructor(message: string, public status = 0, public schoolAccessRequired = false, public code?: string, public fields:Record<string,string> = {}) { super(message); }
}
export async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  let response: Response;
  try { response = await fetch(path, { credentials: 'same-origin', ...options, headers: { ...options.headers, ...(options.body ? { 'Content-Type': 'application/json' } : {}) } }); }
  catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') throw error;
    window.dispatchEvent(new Event('pdr-api-unreachable'));
    throw new ApiError('Не вдалося з’єднатися із сервером. Перевірте підключення та спробуйте ще раз.');
  }
  if (!response.ok) {
    if (response.status === 409) {
      const data = await response.json().catch(() => null);
      const detail = data?.detail;
      throw new ApiError(typeof detail==='string' ? detail : detail?.message || 'Налаштування тесту змінилися. Спробуйте ще раз.',
        409, false, detail?.code);
    }
    if (response.status === 503) {
      if (path === '/api/account/challenge') {
        const data = await response.json().catch(() => null);
        throw new ApiError(typeof data?.detail === 'string' ? data.detail : 'Не вдалося надіслати код. Спробуйте ще раз.',503);
      }
      throw new ApiError('Сервіс тимчасово недоступний. Спробуйте ще раз трохи пізніше.');
    }
    if ([401,403,422,429].includes(response.status)) {
      const data = await response.json().catch(() => null);
      if (typeof data?.detail === 'string') throw new ApiError(data.detail,response.status,
        response.headers?.get?.('X-PDR-Required-Access')==='school',undefined,data.fields||{});
    }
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

export type LeaderboardMode = 'name'|'nickname'|'hidden';
export type NameField = 'first_name'|'last_name'|'middle_name'|'nickname';
export interface AccountAccess {
  authenticated:boolean;login:string|null;admin:boolean;school_access:boolean;device_limit:number;
  research_access?:boolean;
  pilot_alias?:string|null;
  id?:string;providers?:string[];has_password?:boolean;school_until?:string|null;recent_confirmation?:boolean;confirmation_until?:string|null;
  first_name?:string;last_name?:string;middle_name?:string;nickname?:string;email?:string|null;phone?:string;
  email_verified?:boolean;phone_verified?:boolean;leaderboard_visible?:boolean;leaderboard_mode?:LeaderboardMode;
  public_name_status?:'approved'|'pending'|'rejected'|null;public_name_reason?:string|null;nickname_change_required?:boolean;
  nickname_change_reason?:string|null;
  name_reviews?:Partial<Record<NameField,{status:'pending'|'rejected';message:string}>>;
}
export const hasLearningAccess=(account?:AccountAccess)=>!!(account?.admin||account?.school_access||(!account?.pilot_alias&&account?.research_access));
interface SessionIdentity {csrf_token:string;account?:AccountAccess}
let anonymousSession: Promise<SessionIdentity> | null = null;
export function resetAnonymousSession() { anonymousSession = null; }
export function ensureSession() {
  if (!anonymousSession) anonymousSession = request<SessionIdentity>('/api/session').catch(error => { anonymousSession = null; throw error; });
  return anonymousSession;
}
export async function personal<T>(path: string, options: RequestInit = {}, retry = true): Promise<T> {
  const identity = await ensureSession();
  try { return await request<T>(path, { ...options, headers: { ...options.headers, ...(options.method && options.method !== 'GET' ? { 'X-CSRF-Token': identity.csrf_token } : {}) } }); }
  catch (error) { if (retry && error instanceof ApiError && error.status === 401) {
    resetAnonymousSession();
    if (identity.account?.authenticated) window.dispatchEvent(new Event('pdr-session-check'));
    if (!identity.account?.authenticated && !path.startsWith('/api/account/')) return personal<T>(path, options, false);
  } throw error; }
}
export const fetchPersonalTopics = (signal?: AbortSignal, categories: readonly CategoryCode[] = []) => personal<Topic[]>(filtered('/api/me/topics', categories), { signal });
export const fetchDifficultQuestions = (signal?: AbortSignal,collection:'main'|'author'='main') => personal<DifficultyList>(collection==='author'?'/api/editorial-questions':'/api/difficult-questions', { signal });
export const fetchPersonalQuestions = (filter: QuestionFilter, categories: readonly CategoryCode[], topicId: number | null, page = 1, signal?: AbortSignal) => personal<QuestionPage>(filtered(`/api/me/questions?selection_filter=${filter}&page=${page}&page_size=20${topicId ? `&topic_id=${topicId}` : ''}`, categories), { signal });
export const searchQuestions=(spec:SearchSpec,filter:QuestionFilter,categories:CategoryCode[],page:number,signal?:AbortSignal)=>personal<SearchPage>(filtered(`/api/search/questions?${new URLSearchParams({q:spec.query,match:spec.match,sort:spec.sort,selection_filter:filter,page:String(page),page_size:'20',...(spec.material&&spec.material!=='all'?{material:spec.material}:{})})}`,categories),{signal});
export function createRun(topic: Topic, size: TestSize, categories: CategoryCode[], filter: QuestionFilter, requestId: string, signal?: AbortSignal, questionIds?: number[], runType: RunType = 'standard',search?:SearchSpec,source?:PracticeSource) {
  const maximum = topic.filter_counts?.[filter] ?? topic.question_count;
  return personal<ServerRun>('/api/runs', { method: 'POST', signal, body: JSON.stringify({ request_id: requestId, topic_id: runType === 'random' || runType==='search' || questionIds || topic.id < 1 ? null : topic.id, question_ids: questionIds || null, size: size === 'all' ? maximum : Math.min(Number(size), maximum), categories, selection_filter: filter, mode: 'practice', run_type: runType,...(source&&source!=='adaptive'?{study_source:source}:{}),...(search?{search_query:search.query,search_match:search.match,search_sort:search.sort,focus_question_id:search.focusId??null,...(search.material&&search.material!=='all'?{search_material:search.material}:{})}:{}) }) });
}
export const finishRun = (id: string) => personal<{ finished: boolean;review?:import('./types').ReviewOutcome }>(`/api/runs/${id}/finish`, { method: 'POST' });
export const fetchRun = (id: string,page?:number,signal?:AbortSignal) => personal<ServerRun>(`/api/runs/${id}${page?`?page=${page}&page_size=20`:''}`,{signal});
export const fetchExamOptions = (signal?: AbortSignal) => personal<ExamOptions>('/api/exams/options', { signal });
export const fetchCurrentExam = (signal?: AbortSignal) => personal<ExamAttempt | null>('/api/exams/current', { signal });
export const fetchExam = (id: string, signal?: AbortSignal) => personal<ExamAttempt>(`/api/exams/${id}`, { signal });
export const fetchExamHistory = (signal?: AbortSignal) => personal<ExamHistoryItem[]>('/api/exams/history', { signal });
export const startExam = (category: CategoryCode, requestId: string) => personal<ExamAttempt>('/api/exams', { method: 'POST', body: JSON.stringify({ category, request_id: requestId }) });
export const finishExam = (id: string) => personal<ExamAttempt>(`/api/exams/${id}/finish`, { method: 'POST' });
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

export async function submitAnswer(question: Question, ordinal: number, elapsed: number|undefined, categories: readonly CategoryCode[], runId: string, attemptId: string, mode: 'practice' | 'exam' = 'practice'): Promise<AnswerResult> {
  const answer = await personal<AnswerResult>(filtered(mode === 'exam' ? '/api/answers?mode=exam' : '/api/answers', categories), { method: 'POST', body: JSON.stringify({ run_id: runId, attempt_id: attemptId, question_id: question.id, selected_ordinal: ordinal, ...(elapsed!==undefined?{elapsed_ms:Math.min(86_400_000, Math.max(0, Math.round(elapsed)))}:{}) }) });
  if (answer.question_id !== question.id || answer.selected_ordinal !== ordinal || (mode==='practice'||answer.correct_ordinal!==undefined)&&!question.options.some(o => o.ordinal === answer.correct_ordinal)) {
    throw new ApiError('Відповідь сервера не відповідає запитанню. Спробуйте ще раз.');
  }
  return answer;
}

export function safeImageUrl(url: string) { return /^\/api\/images\/[1-9]\d*$/.test(url) ? url : ''; }
