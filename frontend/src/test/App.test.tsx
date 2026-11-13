import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import App from '../App';
import type { AnswerResult, Question, ServerRun } from '../types';

const questions: Question[] = [1, 2, 3].map(id => ({ id, topic_id: 7, source_key: `99:${id}`, body: `Synthetic question ${id}?`, options: [{ ordinal: 1, body: `Option A ${id}` }, { ordinal: 2, body: `Option B ${id}` }], images: [] }));
function ok(value: unknown) { return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(value) } as Response); }
let submissions = 0;
beforeEach(() => {
  sessionStorage.setItem('pdr:splash:seen', '1'); localStorage.clear(); localStorage.setItem('pdr:categories:v1', '["B"]');
  submissions = 0;
  const runs = new Map<string, ServerRun>();
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
    if (url === '/api/session') return ok({ csrf_token: 'synthetic-csrf' });
    if (url.startsWith('/api/me/topics')) return ok([{ id: 7, code: '99', title: 'Synthetic topic', question_count: 3, answered_unique: 0, progress_percent: 0, correct_answers: 0, incorrect_answers: 0, filter_counts: { all: 3, mistakes: 0, new: 3, correct: 0, saved: 0 } }]);
    if (url === '/api/runs') { const data = JSON.parse(init!.body as string); const run: ServerRun = { id: crypto.randomUUID(), mode: 'practice', category_codes: data.categories, selection_filter: data.selection_filter, started_at: new Date().toISOString(), finished_at: null, questions: questions.slice(0, data.size), answers: [] }; runs.set(run.id, run); return ok(run); }
    if (url.endsWith('/finish')) return ok({ finished: true });
    if (url.startsWith('/api/runs/')) return ok(runs.get(url.split('/').pop()!));
    if (url.startsWith('/api/bookmarks/')) return ok({ bookmarked: init?.method === 'PUT' });
    if (url.startsWith('/api/me/questions')) return ok({ items: [], total: 0, total_pages: 0, page: 1, page_size: 20 });
    if (url === '/api/categories') return ok([{ code: 'B', topic_count: 1, question_count: 3 }]);
    if (url.startsWith('/api/questions')) return ok({ items: questions, total: 3, total_pages: 1 });
    if (url.startsWith('/api/answers')) {
      submissions++; const data = JSON.parse(init!.body as string);
      const answer: AnswerResult = { ...data, is_correct: data.selected_ordinal === 1, correct_ordinal: 1, correct_answer: { ordinal: 1, body: `Option A ${data.question_id}` }, history_saved: true }; runs.get(data.run_id)!.answers.push(answer); return ok(answer);
    }
    throw Error('Unexpected test route');
  }));
});
function screenIs(name: string) { expect(document.querySelector(`[data-screen="${name}"]`)).toBeInTheDocument(); }
async function openSettings() {
  render(<App />); fireEvent.click(screen.getByRole('button', { name: 'За темами' }));
  fireEvent.click(await screen.findByRole('button', { name: /Synthetic topic/ }));
  screenIs('settings'); expect(document.querySelector('[data-screen="topics"]')).not.toBeInTheDocument();
}
async function begin() {
  await openSettings(); fireEvent.click(screen.getByRole('button', { name: 'ПОЧАТИ ТЕСТ' }));
  await screen.findByRole('heading', { name: 'Synthetic question 1?' }); screenIs('quiz');
  expect(document.querySelector('[data-screen="settings"]')).not.toBeInTheDocument();
}
function option(text: string) { return screen.getByRole('button', { name: new RegExp(text) }); }

describe('separate training screens', () => {
  it('keeps the seven formats and navigation tabs', async () => {
    render(<App />); expect(screen.getAllByText('У розробці')).toHaveLength(4);
    for (const tab of ['Теорія', 'Іспит']) {
      fireEvent.click(screen.getByRole('button', { name: tab })); expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent(tab); expect(screen.getByText('У розробці')).toBeInTheDocument();
    }
    fireEvent.click(screen.getByRole('button', { name: 'Параметри' })); expect(screen.getByText('Розроблено karaiuz')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Тести' })); await screen.findByText('1 тема · 3 запитання');
  });
  it('requires a category and returns directly to the topic list after choosing it', async () => {
    localStorage.clear(); render(<App />); fireEvent.click(screen.getByRole('button', { name: 'За темами' })); screenIs('category-required');
    expect(screen.queryByRole('button', { name: 'ПОЧАТИ ТЕСТ' })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Перейти до вибору категорії' }));
    expect(screen.getByRole('heading', { name: 'Вибір категорії' })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('checkbox', { name: 'Категорія B' })); fireEvent.click(screen.getByRole('button', { name: 'Зберегти вибір' }));
    await screen.findByRole('button', { name: /Synthetic topic/ }); screenIs('topics');
    expect(localStorage.getItem('pdr:categories:v1')).toBe('["B"]');
  });
  it('preserves quantity and topic search across Back and caps quick choices', async () => {
    await openSettings(); const slider = screen.getByRole('slider', { name: /Кількість запитань/ });
    expect(slider).toHaveAttribute('max', '3'); fireEvent.change(slider, { target: { value: '2' } });
    fireEvent.click(screen.getByRole('button', { name: 'Назад' })); screenIs('topics');
    expect(screen.queryByRole('slider')).not.toBeInTheDocument();
    fireEvent.change(screen.getByRole('textbox', { name: 'Знайти тему' }), { target: { value: 'Synthetic' } });
    fireEvent.click(screen.getByRole('button', { name: /Synthetic topic/ })); expect(screen.getByRole('slider')).toHaveValue('2');
    for (const label of ['10', '20', 'Усі']) { fireEvent.click(screen.getByRole('button', { name: label })); expect(screen.getByRole('slider')).toHaveValue('3'); }
    fireEvent.click(screen.getByRole('button', { name: 'Назад' })); expect(screen.getByRole('textbox', { name: 'Знайти тему' })).toHaveValue('Synthetic');
    expect(window.scrollTo).toHaveBeenCalledWith({ top: 0, behavior: 'auto' });
  });
  it('defaults to twenty or to all available questions after filtering', async () => {
    const original = vi.mocked(fetch).getMockImplementation()!;
    vi.mocked(fetch).mockImplementation((url, init) => String(url).startsWith('/api/me/topics') ? ok([{ id: 7, code: '99', title: 'Synthetic topic', question_count: 25, answered_unique: 0, progress_percent: 0, correct_answers: 0, incorrect_answers: 0, filter_counts: { all: 25, mistakes: 5, new: 25, correct: 0, saved: 0 } }]) : original(url, init));
    await openSettings(); expect(screen.getByRole('slider')).toHaveValue('20'); expect(screen.getByRole('button', { name: '20' })).toHaveAttribute('aria-pressed', 'true');
    fireEvent.click(screen.getByRole('radio', { name: 'Мої помилки' })); expect(screen.getByRole('slider')).toHaveValue('5'); expect(screen.getByRole('button', { name: 'Усі' })).toHaveAttribute('aria-pressed', 'true');
  });
  it('enables persistent history filters and updates the available quantity', async () => {
    await openSettings(); expect(screen.getByRole('radio', { name: 'Усі' })).toBeChecked();
    expect(screen.getByRole('radio', { name: /Мої помилки/ })).toBeEnabled(); fireEvent.click(screen.getByRole('radio', { name: /Мої помилки/ })); expect(screen.getByRole('button', { name: 'ПОЧАТИ ТЕСТ' })).toBeDisabled(); expect(screen.getByRole('slider')).toHaveAttribute('max', '0'); expect(screen.getByRole('slider')).toHaveValue('0'); fireEvent.click(screen.getByRole('radio', { name: /Нові/ })); expect(screen.getByRole('button', { name: 'ПОЧАТИ ТЕСТ' })).toBeEnabled();
    expect(screen.getByText(/Пройдено 0 із 3/)).toBeInTheDocument();
    expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '0'); expect(screen.queryByText('100%')).not.toBeInTheDocument();
  });
  it('checks answers only after POST, navigates and displays a separate result screen', async () => {
    await begin(); expect(document.querySelector('.correct')).not.toBeInTheDocument(); expect(submissions).toBe(0);
    fireEvent.click(option('Option B 1')); await screen.findByText('Цього разу — помилка');
    expect(option('Option A 1')).toHaveClass('correct'); expect(option('Option B 1')).toHaveClass('incorrect');
    fireEvent.click(screen.getByRole('button', { name: 'Далі' })); fireEvent.click(screen.getByRole('button', { name: 'Далі' }));
    fireEvent.click(screen.getByRole('button', { name: 'Перейти до запитання 2' })); fireEvent.click(screen.getByRole('button', { name: 'Перейти до запитання 1' }));
    expect(option('Option B 1')).toBeDisabled(); expect(submissions).toBe(1); expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '1');
    for (const id of [2, 3]) { fireEvent.click(screen.getByRole('button', { name: `Перейти до запитання ${id}` })); fireEvent.click(option(`Option A ${id}`)); await screen.findByText('Правильно! Так тримати.'); }
    fireEvent.click(screen.getByRole('button', { name: 'Далі' })); await screen.findByRole('heading', { name: 'Тест завершено' }); screenIs('results');
    expect(document.querySelector('[data-screen="quiz"]')).not.toBeInTheDocument(); expect(document.querySelector('.result-ring strong')).toHaveTextContent('67%');
    fireEvent.click(screen.getByRole('button', { name: /Пройти ще раз/ })); await screen.findByText('Synthetic question 1?'); expect(option('Option B 1')).toBeEnabled();
  });
  it('separates unanswered questions and supports returning from results to settings', async () => {
    await begin(); fireEvent.click(option('Option A 1')); await screen.findByText('Правильно! Так тримати.');
    fireEvent.click(screen.getByRole('button', { name: 'Завершити тест' })); let dialog = screen.getByRole('dialog'); expect(dialog).toHaveTextContent('Запитань без відповіді: 2');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Продовжити тест' }));
    fireEvent.click(screen.getByRole('button', { name: 'Завершити тест' })); dialog = screen.getByRole('dialog'); fireEvent.click(within(dialog).getByRole('button', { name: 'Результати' }));
    await screen.findByRole('heading', { name: 'Тест завершено' }); expect(document.querySelector('.result-ring strong')).toHaveTextContent('100%'); expect(document.querySelectorAll('.result-stats strong')[2]).toHaveTextContent('2');
    fireEvent.click(screen.getByRole('button', { name: 'Назад' })); screenIs('settings');
  });
  it('locks repeat submissions and preserves the current test when switching tabs', async () => {
    await begin(); fireEvent.click(option('Option A 1')); fireEvent.click(option('Option A 1')); await screen.findByText('Правильно! Так тримати.'); expect(submissions).toBe(1);
    fireEvent.click(screen.getByRole('button', { name: 'Теорія' })); fireEvent.click(screen.getByRole('button', { name: 'Тести' })); expect(option('Option A 1')).toHaveClass('correct');
  });
  it('allows retry after a failed answer without counting it', async () => {
    await begin(); const original = vi.mocked(fetch).getMockImplementation()!; let fail = true;
    vi.mocked(fetch).mockImplementation((url, init) => { if (String(url).startsWith('/api/answers') && fail) { fail = false; return Promise.resolve({ ok: false, status: 503 } as Response); } return original(url, init); });
    fireEvent.click(option('Option A 1')); await screen.findByRole('alert'); expect(option('Option A 1')).toBeEnabled(); expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '0');
    fireEvent.click(option('Option A 1')); await screen.findByText('Правильно! Так тримати.');
    const attempts = vi.mocked(fetch).mock.calls.filter(([url]) => String(url).startsWith('/api/answers')).map(([, init]) => JSON.parse(init!.body as string));
    expect(attempts).toHaveLength(2); expect(attempts[0].attempt_id).toBe(attempts[1].attempt_id); expect(attempts[0].run_id).toBe(attempts[1].run_id);
  });
  it('reconciles a committed answer whose HTTP response was lost before showing results', async () => {
    await begin(); const original = vi.mocked(fetch).getMockImplementation()!; let lose = true;
    vi.mocked(fetch).mockImplementation(async (url, init) => { const response = await original(url, init); if (String(url).startsWith('/api/answers') && lose) { lose = false; throw new TypeError('Lost response after commit'); } return response; });
    fireEvent.click(option('Option A 1')); await screen.findByRole('alert'); expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '0');
    fireEvent.click(screen.getByRole('button', { name: 'Назад' })); fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Результати' }));
    await screen.findByRole('heading', { name: 'Тест завершено' }); expect(document.querySelector('.result-ring strong')).toHaveTextContent('100%'); expect(document.querySelectorAll('.result-stats strong')[0]).toHaveTextContent('1'); expect(submissions).toBe(1);
  });
  it('finishes the server run on exit and returns directly to topics', async () => {
    await begin(); fireEvent.click(screen.getByRole('button', { name: 'Назад' })); fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Продовжити тест' })); screenIs('quiz');
    fireEvent.click(screen.getByRole('button', { name: 'Назад' })); fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Вийти' })); await screen.findByRole('heading', { name: 'Теми' }); screenIs('topics');
  });
  it('aborts a pending test when returning to topics and ignores its late response', async () => {
    await openSettings(); let resolve!: (r: Response) => void; let signal: AbortSignal | null | undefined;
    vi.mocked(fetch).mockImplementation((_url, init) => { signal = init?.signal; return new Promise<Response>(r => { resolve = r; }); });
    fireEvent.click(screen.getByRole('button', { name: 'ПОЧАТИ ТЕСТ' })); await waitFor(() => expect(signal).toBeDefined()); fireEvent.click(screen.getByRole('button', { name: 'Назад' })); expect(signal?.aborted).toBe(true);
    await act(async () => resolve({ ok: true, status: 200, json: async () => ({ items: questions, total: 3, total_pages: 1 }) } as Response)); screenIs('topics');
    expect(screen.queryByText('Synthetic question 1?')).not.toBeInTheDocument();
  });
  it('sends the same restored multi-category filter for all API calls', async () => {
    localStorage.setItem('pdr:categories:v1', '["A","B"]'); await begin(); fireEvent.click(option('Option A 1')); await screen.findByText('Правильно! Так тримати.');
    const calls = vi.mocked(fetch).mock.calls.map(([url]) => new URL(String(url), 'http://localhost'));
    for (const path of ['/api/me/topics', '/api/answers']) expect(calls.find(url => url.pathname === path)?.searchParams.getAll('categories')).toEqual(['A', 'B']);
  });
  it('confirms category changes before clearing an unfinished test', async () => {
    await begin(); fireEvent.click(screen.getByRole('button', { name: 'Параметри' })); fireEvent.click(screen.getByRole('button', { name: /Вибір категорії/ }));
    fireEvent.click(screen.getByRole('checkbox', { name: 'Категорія A' })); fireEvent.click(screen.getByRole('button', { name: 'Зберегти вибір' }));
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Продовжити тест' })); expect(localStorage.getItem('pdr:categories:v1')).toBe('["B"]');
    fireEvent.click(screen.getByRole('button', { name: 'Зберегти вибір' })); fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Змінити категорії' }));
    expect(localStorage.getItem('pdr:categories:v1')).toBe('["A","B"]'); fireEvent.click(screen.getByRole('button', { name: 'Тести' })); await screen.findByRole('heading', { name: 'Теми' }); screenIs('topics');
  });
  it('adds and removes a bookmark through the protected API', async () => {
    await begin(); fireEvent.click(screen.getByRole('button', { name: 'Зберегти запитання' }));
    expect(await screen.findByRole('button', { name: 'Прибрати зі збережених' })).toHaveAttribute('aria-pressed', 'true');
    fireEvent.click(screen.getByRole('button', { name: 'Прибрати зі збережених' }));
    expect(await screen.findByRole('button', { name: 'Зберегти запитання' })).toHaveAttribute('aria-pressed', 'false');
    expect(vi.mocked(fetch).mock.calls.filter(([url]) => String(url).startsWith('/api/bookmarks/')).map(([, init]) => init?.method)).toEqual(['PUT', 'DELETE']);
  });
  it('opens mistakes and saved questions as separate screens with topic filtering', async () => {
    render(<App />); fireEvent.click(screen.getByRole('button', { name: 'Мої помилки' })); screenIs('mistakes');
    await screen.findByText('Помилок за цими фільтрами немає');
    fireEvent.click(screen.getByRole('button', { name: 'Назад' }));
    fireEvent.click(screen.getByRole('button', { name: 'Збережені питання' })); screenIs('saved');
    await screen.findByText('Збережених питань за цими фільтрами немає');
    fireEvent.change(screen.getByRole('combobox', { name: 'Фільтр за темою' }), { target: { value: '7' } });
    await waitFor(() => expect(vi.mocked(fetch).mock.calls.some(([url]) => String(url).includes('selection_filter=saved') && String(url).includes('topic_id=7'))).toBe(true));
  });
});
