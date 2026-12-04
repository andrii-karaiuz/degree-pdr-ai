import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import App from '../App';
import type { AnswerResult, Question, ServerRun } from '../types';
import { DEFAULT_PREFERENCES } from '../preferences';

const questions: Question[] = [1, 2, 3].map(id => ({ id, topic_id: 7, source_key: `99:${id}`, body: `Synthetic question ${id}?`, options: [{ ordinal: 1, body: `Option A ${id}` }, { ordinal: 2, body: `Option B ${id}` }], images: [] }));
function ok(value: unknown) { return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(value) } as Response); }
let submissions = 0;
beforeEach(() => {
  history.replaceState({},'','/');
  sessionStorage.setItem('pdr:splash:seen', '1'); localStorage.clear(); localStorage.setItem('pdr:categories:v1', '["B"]');
  submissions = 0;
  const runs = new Map<string, ServerRun>();
  let savedPreferences={...DEFAULT_PREFERENCES,categories:[] as typeof DEFAULT_PREFERENCES.categories};
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
    if (url === '/api/account/leaderboard') return ok({items:[]});
    if (url === '/api/session') return ok({ csrf_token: 'synthetic-csrf' });
    if (url === '/api/me/preferences') {
      if(init?.method==='PATCH')savedPreferences={...savedPreferences,...JSON.parse(init.body as string),revision:savedPreferences.revision+1,initialized:true};
      return ok(savedPreferences);
    }
    if(url.startsWith('/api/me/statistics'))return ok({overall:{answered_unique:0,correct_answers:0,incorrect_answers:0,bookmarked:0,completed_exams:0},selected_categories:savedPreferences.categories,selected:null});
    if(url==='/api/me/progress/reset-status')return ok({active_sessions:[],preview:{}});
    if (url === '/api/theory') return ok({ revision: { id: 1, edition_date: '2026-10-14', source_url: 'https://zakon.rada.gov.ua/' }, sections: [] });
    if (url === '/api/theory/state') return ok({ bookmarks: [], progress: null, font_size: 18 });
    if (url === '/api/theory/videos') return ok([]);
    if (url === '/api/exams/current') return ok(null);
    if (url === '/api/exams/history') return ok([]);
    if (url === '/api/exams/options') return ok({ categories: [{ code: 'B', groups: {}, unassigned: 0, available: true }], quotas: { road_rules: 10, safety: 4, vehicle: 4, first_aid: 2 }, duration_seconds: 1200, maximum_errors: 2, mapping_version: 'synthetic', official_classifier_verified: false, notice: 'Synthetic mapping notice' });
    if (url.startsWith('/api/difficult-questions')) return ok({ items: [], total: 0, max_questions: 100, minimum_profiles: 5, source: 'local_learner_history', method: 'first_answer_error_rate', status: 'insufficient_data', calculated_at: new Date().toISOString() });
    if (url.startsWith('/api/me/topics')) return ok([{ id: 7, code: '99', title: 'Synthetic topic', question_count: 3, answered_unique: 0, correct_unique: 0, progress_percent: 0, correct_answers: 0, incorrect_answers: 0, filter_counts: { all: 3, mistakes: 0, new: 3, correct: 0, saved: 0 } }]);
    if (url === '/api/runs') { const data = JSON.parse(init!.body as string); const run: ServerRun = { id: crypto.randomUUID(), mode: 'practice', run_type: data.run_type || 'standard', category_codes: data.categories, selection_filter: data.selection_filter, started_at: new Date().toISOString(), finished_at: null, questions: questions.slice(0, data.size), answers: [] }; runs.set(run.id, run); return ok(run); }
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
  it('keeps the cabinet URL on repeated entry and returns to tests when browser history leaves it',async()=>{
    render(<App/>);
    fireEvent.click(screen.getByRole('button',{name:'Кабінет'}));
    await screen.findByRole('heading',{name:'Кабінет'});
    expect(location.hash).toBe('#parameters');
    fireEvent.click(within(screen.getByRole('banner')).getByRole('button',{name:'Увійти'}));
    expect(location.hash).toBe('#parameters/login');
    history.replaceState({},'','/');
    fireEvent(window,new PopStateEvent('popstate'));
    expect(await screen.findByRole('heading',{name:'Як тренуємося сьогодні?'})).toBeVisible();
    fireEvent.click(screen.getByRole('button',{name:'Кабінет'}));
    await screen.findByRole('heading',{name:'Кабінет'});
    fireEvent.click(screen.getByRole('button',{name:'На головний екран «Тести»'}));
    expect(location.hash).toBe('');
    expect(await screen.findByRole('heading',{name:'Як тренуємося сьогодні?'})).toBeVisible();
  });

  it('shares unique-question progress across the header and settings and refreshes it after answers', async () => {
    const original=vi.mocked(fetch).getMockImplementation()!;
    const account={authenticated:true,login:'student@example.test',admin:false,school_access:false,device_limit:3};
    const answered=new Set<number>();
    const mastered=new Set<number>();
    vi.mocked(fetch).mockImplementation(async (url,init)=>{
      const path=String(url);
      if(path==='/api/session')return ok({csrf_token:'synthetic-csrf',account});
      if(path==='/api/account')return ok(account);
      if(path==='/api/account/methods')return ok({email:true,phone:false,google:false});
      if(path==='/api/me/preferences' && !init?.method)return ok({...DEFAULT_PREFERENCES,categories:['B'],initialized:true,revision:1});
      if(path.startsWith('/api/me/statistics')){
        const counts={answered_unique:answered.size,correct_unique:mastered.size,correct_answers:mastered.size,incorrect_answers:submissions-mastered.size,bookmarked:0,completed_exams:0};
        return ok({overall:counts,selected_categories:['B'],selected:{...counts,total_questions:3,progress_percent:Math.round(mastered.size/3*100)}});
      }
      if(path.startsWith('/api/answers')){
        const body=JSON.parse(String(init?.body));
        answered.add(body.question_id);if(body.selected_ordinal===1)mastered.add(body.question_id);
      }
      return original(url,init);
    });
    await begin();
    const header=within(screen.getByRole('banner'));
    expect(await header.findByRole('button',{name:'Кабінет. Прогрес за темами: 0%'})).toHaveTextContent('S');
    fireEvent.click(option('Option A 1'));
    await header.findByRole('button',{name:'Кабінет. Прогрес за темами: 33%'});
    fireEvent.click(screen.getByRole('button',{name:'Далі'}));
    fireEvent.click(option('Option B 2'));
    await header.findByRole('button',{name:'Кабінет. Прогрес за темами: 33%'});
    fireEvent.click(header.getByRole('button',{name:/Кабінет/}));
    const progress=await screen.findByRole('region',{name:'Мій прогрес'});
    expect(within(progress).getByText('Унікальних правильно розв’язаних')).toBeVisible();expect(within(progress).queryByText('33%')).toBeNull();
    expect(screen.getAllByRole('heading',{name:'Мій прогрес'})).toHaveLength(1);

    expect(document.querySelector('.header-account .progress-avatar-value')).toHaveAttribute('stroke-dasharray','33 100');
    fireEvent.click(header.getByRole('button',{name:/Кабінет/}));
    await waitFor(()=>expect(screen.getByRole('heading',{name:'Кабінет'})).toHaveFocus());
    expect(screen.queryByRole('heading',{name:'Вхід до акаунта'})).toBeNull();
  });
  it('keeps account entry visible when the API session has no account support', async () => {
    render(<App/>);
    fireEvent.click(screen.getByRole('button',{name:'Кабінет'}));
    fireEvent.click(await screen.findByRole('button',{name:'Увійти / Реєстрація'}));
    const account = await screen.findByRole('region',{name:'Мій акаунт'});
    expect(within(account).getByRole('button',{name:'Увійти'})).toBeVisible();
    expect(within(account).getByRole('button',{name:'Зареєструватися'})).toBeVisible();
    expect(await within(account).findByText(/Сервіс акаунтів недоступний/)).toBeVisible();
    expect(screen.queryByRole('region',{name:'Мій прогрес'})).toBeNull();
    fireEvent.click(within(screen.getByRole('banner')).getByRole('button',{name:'Увійти'}));
    expect(await screen.findByRole('heading',{name:'Вхід до акаунта'})).toBeVisible();
  });
  it.each([['За темами','topics'],['Випадкові питання','random-settings'],['Мої помилки','mistakes']])('keeps the requested %s screen while server categories are still loading', async (label, destination) => {
    localStorage.clear();
    const original=vi.mocked(fetch).getMockImplementation()!;
    let resolvePreferences!:(value:Response)=>void;
    const delayed=new Promise<Response>(resolve=>{resolvePreferences=resolve;});
    vi.mocked(fetch).mockImplementation((url,init)=>String(url)==='/api/me/preferences'&&(!init?.method||init.method==='GET')?delayed:original(url,init));
    render(<App/>);fireEvent.click(screen.getByRole('button',{name:label}));
    await act(async()=>{resolvePreferences({ok:true,status:200,json:async()=>({...DEFAULT_PREFERENCES,categories:['B'],initialized:true,revision:1})} as Response);});
    await waitFor(()=>screenIs(destination));
    expect(document.querySelector('[data-screen="category-required"]')).not.toBeInTheDocument();
    expect(vi.mocked(fetch).mock.calls.some(([url,init])=>String(url)==='/api/me/preferences'&&init?.method==='PATCH')).toBe(false);
  });
  it('opens our difficulty ranking with an honest empty state instead of manufacturing a top 100', async () => {
    render(<App />); fireEvent.click(screen.getByRole('button', { name: '100 найпоширеніших помилок' }));
    await screen.findByText('До повної сотні бракує 100 запитань.'); screenIs('difficult');
    expect(screen.getByRole('button', { name: 'Пройти всі' })).toBeDisabled();
    expect(document.querySelector('.format-list')).not.toBeInTheDocument();
    expect(vi.mocked(fetch).mock.calls.some(([url]) => String(url) === '/api/difficult-questions')).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: 'Назад' })); expect(document.querySelector('.format-list')).toBeInTheDocument();
  });
  it('trains a supplied ranking through the existing quiz and uses all, not the personal mistakes filter', async () => {
    const original = vi.mocked(fetch).getMockImplementation()!;
    // Explicit synthetic fixture metrics; never sent to a running backend.
    vi.mocked(fetch).mockImplementation(async (url, init) => {
      if (String(url).startsWith('/api/difficult-questions')) return ok({ items: [{ ...questions[0], ranking: { position: 1, learner_profiles: 5, first_errors: 3, error_percent: 60 } }], total: 1, max_questions: 100, minimum_profiles: 5, source: 'local_learner_history', method: 'first_answer_error_rate', status: 'ready', calculated_at: new Date().toISOString() });
      return original(url, init);
    });
    render(<App />); fireEvent.click(screen.getByRole('button', { name: '100 найпоширеніших помилок' }));
    await screen.findByText('Складність: 0.0'); fireEvent.click(screen.getByRole('button', { name: 'Пройти всі' }));
    await screen.findByRole('heading', { name: 'Synthetic question 1?' }); screenIs('quiz');
    const call = vi.mocked(fetch).mock.calls.find(([url]) => url === '/api/runs')!;
    expect(JSON.parse(call[1]!.body as string)).toMatchObject({ selection_filter: 'all', question_ids: [1], mode: 'practice', size: 1 });
    fireEvent.click(option('Option A 1')); await screen.findByText('Правильно! Так тримати.'); fireEvent.click(screen.getByRole('button', { name: 'Далі' })); await screen.findByRole('heading', { name: 'Тест завершено' });
    fireEvent.click(screen.getByRole('button', { name: 'Повернутися до основних 100' })); await screen.findByRole('heading', { name: '100 найпоширеніших помилок' }); screenIs('difficult'); expect(submissions).toBe(1);
  });
  it('starts an author selection without exposing a key and returns to that collection after practice',async()=>{
    const original=vi.mocked(fetch).getMockImplementation()!;
    vi.mocked(fetch).mockImplementation((url,init)=>String(url).startsWith('/api/editorial-questions')?ok({items:[{...questions[0],ranking:{position:null,current_score:20,learner_profiles:0,first_errors:0,error_percent:null}}],total:1,max_questions:null,minimum_profiles:20,status:'ready'}):original(url,init));
    render(<App/>);fireEvent.click(screen.getByRole('button',{name:'100 найпоширеніших помилок'}));
    fireEvent.click(await screen.findByRole('tab',{name:'Додаткові 100 від автошколи'}));
    await screen.findByRole('button',{name:'Пройти всі'});screenIs('author');
    fireEvent.click(screen.getByRole('button',{name:'Пройти всі'}));await screen.findByRole('heading',{name:'Synthetic question 1?'});
    expect(screen.getByRole('button',{name:'Пояснення'})).toBeDisabled();
    expect(JSON.parse(vi.mocked(fetch).mock.calls.find(([u])=>u==='/api/runs')![1]!.body as string)).toMatchObject({selection_filter:'all',question_ids:[1]});
    fireEvent.click(option('Option A 1'));await screen.findByText('Правильно! Так тримати.');fireEvent.click(screen.getByRole('button',{name:'Далі'}));await screen.findByRole('heading',{name:'Тест завершено'});
    fireEvent.click(screen.getByRole('button',{name:'Повернутися до додаткових 100'}));await screen.findByRole('heading',{name:'100 найпоширеніших помилок'});screenIs('author');expect(screen.getByRole('tab',{name:'Додаткові 100 від автошколи'})).toHaveAttribute('aria-selected','true');
  });
  it('returns home from inner screens and tabs without resetting categories, and does nothing on home', async () => {
    render(<App />); await screen.findByText('1 тема · 3 запитання');
    const home = () => fireEvent.click(screen.getByRole('button', { name: 'На головний екран «Тести»' }));
    const formats = document.querySelector('.format-list'); const calls = vi.mocked(fetch).mock.calls.length;
    home(); expect(document.querySelector('.format-list')).toBe(formats); expect(vi.mocked(fetch).mock.calls.length).toBe(calls);
    fireEvent.click(screen.getByRole('button', { name: 'За темами' })); screenIs('topics'); home(); expect(document.querySelector('.format-list')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'За темами' })); fireEvent.click(await screen.findByRole('button', { name: /Synthetic topic/ })); screenIs('settings'); home(); expect(document.querySelector('[data-screen="settings"]')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Випадкові питання' })); await screen.findByRole('slider'); screenIs('random-settings'); home(); expect(document.querySelector('.format-list')).toBeInTheDocument();
    for (const tab of ['Теорія', 'Іспит', 'Кабінет']) {
      fireEvent.click(screen.getByRole('button', { name: tab })); home(); await waitFor(() => expect(document.querySelector('.format-list')).toBeInTheDocument());
    }
    expect(localStorage.getItem('pdr:categories:v1')).toBe('["B"]'); expect(submissions).toBe(0);
  });
  it('uses the existing exit dialog for the header, preserves the question on Continue and clears the home destination', async () => {
    await begin(); fireEvent.click(option('Option B 1')); await screen.findByText('Цього разу — помилка');
    fireEvent.click(screen.getByRole('button', { name: 'Далі' })); expect(document.querySelector('.quiz-counter')).toHaveTextContent('2 / 3');
    fireEvent.click(screen.getByRole('img', { name: 'Логотип Корпорації Автошкіл' }));
    expect(await screen.findByRole('heading', { name: 'Вийти з тесту?' })).toBeInTheDocument(); expect(screen.getAllByRole('dialog')).toHaveLength(1);
    fireEvent.click(screen.getByRole('button', { name: 'Продовжити тест' })); expect(document.querySelector('.quiz-counter')).toHaveTextContent('2 / 3');
    fireEvent.click(screen.getByRole('button', { name: 'Перейти до запитання 1' })); expect(option('Option B 1')).toBeDisabled(); expect(submissions).toBe(1);
    expect(vi.mocked(fetch).mock.calls.filter(([url]) => String(url).endsWith('/finish'))).toHaveLength(0);
    fireEvent.click(screen.getByRole('button', { name: 'Назад' })); fireEvent.click(screen.getByRole('button', { name: 'Вийти' }));
    await screen.findByRole('heading', { name: 'Тести за темами' }); screenIs('topics');
  });
  it('exits a random test to home through the header while preserving category and answer history', async () => {
    render(<App />); fireEvent.click(screen.getByRole('button', { name: 'Випадкові питання' })); await screen.findByRole('slider');
    fireEvent.click(screen.getByRole('button', { name: 'ПОЧАТИ ТЕСТ' })); await screen.findByRole('heading', { name: 'Synthetic question 1?' });
    fireEvent.click(option('Option A 1')); await screen.findByText('Правильно! Так тримати.');
    fireEvent.click(screen.getByRole('button', { name: 'На головний екран «Тести»' })); await screen.findByRole('heading', { name: 'Вийти з тесту?' });
    fireEvent.click(screen.getByRole('button', { name: 'Вийти' })); await waitFor(() => expect(document.querySelector('.format-list')).toBeInTheDocument());
    expect(document.querySelector('[data-screen="quiz"]')).not.toBeInTheDocument(); expect(localStorage.getItem('pdr:categories:v1')).toBe('["B"]'); expect(submissions).toBe(1);
    expect(vi.mocked(fetch).mock.calls.filter(([url]) => String(url).endsWith('/finish'))).toHaveLength(1);
  });
  it('keeps Results from a header exit and can then return home without finishing a second time', async () => {
    await begin(); fireEvent.click(option('Option A 1')); await screen.findByText('Правильно! Так тримати.');
    fireEvent.click(screen.getByRole('button', { name: 'На головний екран «Тести»' })); await screen.findByRole('heading', { name: 'Вийти з тесту?' });
    fireEvent.click(screen.getByRole('button', { name: 'Результати' })); await screen.findByRole('heading', { name: 'Тест завершено' });
    expect(document.querySelector('.result-ring strong')).toHaveTextContent('100%');
    fireEvent.click(screen.getByRole('button', { name: 'На головний екран «Тести»' })); expect(document.querySelector('.format-list')).toBeInTheDocument();
    expect(vi.mocked(fetch).mock.calls.filter(([url]) => String(url).endsWith('/finish'))).toHaveLength(1); expect(submissions).toBe(1);
  });
  it('guards a suspended unfinished quiz when the header is clicked from another bottom tab', async () => {
    await begin(); fireEvent.click(screen.getByRole('button', { name: 'Далі' }));
    fireEvent.click(screen.getByRole('button', { name: 'Теорія' })); expect(document.querySelector('[data-screen="quiz"]')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'На головний екран «Тести»' })); await screen.findByRole('heading', { name: 'Вийти з тесту?' });
    fireEvent.click(screen.getByRole('button', { name: 'Продовжити тест' })); screenIs('quiz'); expect(document.querySelector('.quiz-counter')).toHaveTextContent('2 / 3');
    fireEvent.click(screen.getByRole('button', { name: 'На головний екран «Тести»' })); await screen.findByRole('heading', { name: 'Вийти з тесту?' });
    fireEvent.click(screen.getByRole('button', { name: 'Вийти' })); await waitFor(() => expect(document.querySelector('.format-list')).toBeInTheDocument()); expect(submissions).toBe(0);
  });
  it('keeps the header exit pending after a finish error and retries without resubmitting answers', async () => {
    await begin(); fireEvent.click(option('Option A 1')); await screen.findByText('Правильно! Так тримати.');
    const original = vi.mocked(fetch).getMockImplementation()!; let failed = false;
    vi.mocked(fetch).mockImplementation((url, init) => { if (String(url).endsWith('/finish') && !failed) { failed = true; return Promise.reject(new Error('Synthetic connection error')); } return original(url, init); });
    fireEvent.click(screen.getByRole('button', { name: 'На головний екран «Тести»' })); await screen.findByRole('heading', { name: 'Вийти з тесту?' }); fireEvent.click(screen.getByRole('button', { name: 'Вийти' }));
    await within(screen.getByRole('dialog')).findByRole('alert'); screenIs('quiz'); expect(document.querySelector('.format-list')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Вийти' })); await waitFor(() => expect(document.querySelector('.format-list')).toBeInTheDocument()); expect(submissions).toBe(1);
  });
  it('keeps Back and retry available if random pool loading fails', async () => {
    const original = vi.mocked(fetch).getMockImplementation()!;
    vi.mocked(fetch).mockImplementation((url, init) => String(url).startsWith('/api/me/topics') ? Promise.resolve({ ok: false, status: 503 } as Response) : original(url, init));
    render(<App />); fireEvent.click(screen.getByRole('button', { name: 'Випадкові питання' }));
    await screen.findByRole('alert'); screenIs('random-settings');
    expect(screen.getByRole('button', { name: /Спробувати ще раз/ })).toBeEnabled();
    expect(screen.queryByRole('button', { name: 'ПОЧАТИ ТЕСТ' })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Назад' })); expect(document.querySelector('.format-list')).toBeInTheDocument();
  });
  it('opens random settings, defaults to twenty and caps the requested size to the active filter', async () => {
    const original = vi.mocked(fetch).getMockImplementation()!;
    vi.mocked(fetch).mockImplementation((url, init) => String(url).startsWith('/api/me/topics') ? ok([{ id: 7, code: '99', title: 'Synthetic topic', question_count: 25, filter_counts: { all: 25, new: 7, mistakes: 2, correct: 0, saved: 0 } }]) : original(url, init));
    render(<App />); fireEvent.click(screen.getByRole('button', { name: 'Випадкові питання' }));
    await screen.findByRole('slider'); screenIs('random-settings');
    expect(document.querySelector('.format-list')).not.toBeInTheDocument(); expect(screen.queryByText('Категорії: B')).toBeNull();
    expect(screen.getByRole('heading', { name: 'Випадкові питання' })).toBeInTheDocument();
    expect(screen.queryByText('ПРАКТИКА З РІЗНИХ ТЕМ', { exact: true })).not.toBeInTheDocument();
    expect(document.querySelector('.settings-topic-summary')).not.toBeInTheDocument();
    expect(screen.getByRole('slider')).toHaveValue('20');
    fireEvent.click(screen.getByRole('button', { name: 'Усі' })); expect(screen.getByRole('slider')).toHaveValue('25');
    fireEvent.click(screen.getByRole('button', { name: '10' })); expect(screen.getByRole('slider')).toHaveValue('10');
    fireEvent.click(screen.getByRole('button', { name: '20' }));
    fireEvent.click(screen.getByRole('radio', { name: 'Нові (ще не пройдені)' })); expect(screen.getByRole('slider')).toHaveValue('7');
    fireEvent.click(screen.getByRole('radio', { name: 'Правильно пройдені' })); expect(screen.getByRole('slider')).toHaveValue('0'); expect(screen.getByRole('button', { name: 'ПОЧАТИ ТЕСТ' })).toBeDisabled();
    fireEvent.click(screen.getByRole('radio', { name: 'Мої помилки' })); expect(screen.getByRole('slider')).toHaveValue('2');
    fireEvent.click(screen.getByRole('button', { name: 'ПОЧАТИ ТЕСТ' })); await screen.findByRole('heading', { name: 'Synthetic question 1?' }); screenIs('quiz');
    const call = vi.mocked(fetch).mock.calls.find(([url]) => url === '/api/runs')!; const body = JSON.parse(call[1]!.body as string);
    expect(body).toMatchObject({ run_type: 'random', mode: 'practice', topic_id: null, question_ids: null, size: 2, categories: ['B'], selection_filter: 'mistakes' });
    expect(screen.getByText('ВИПАДКОВА ПРАКТИКА')).toBeInTheDocument();
  });
  it('uses the shared quiz, saved answers, exit results and returns to random settings', async () => {
    render(<App />); fireEvent.click(screen.getByRole('button', { name: 'Випадкові питання' })); await screen.findByRole('slider');
    fireEvent.change(screen.getByRole('slider'), { target: { value: '2' } }); fireEvent.click(screen.getByRole('button', { name: 'ПОЧАТИ ТЕСТ' }));
    await screen.findByRole('heading', { name: 'Synthetic question 1?' }); fireEvent.click(option('Option A 1')); await screen.findByText('Правильно! Так тримати.');
    fireEvent.click(screen.getByRole('button', { name: 'Далі' })); await screen.findByRole('heading', { name: 'Synthetic question 2?' });
    fireEvent.click(screen.getByRole('button', { name: 'Перейти до запитання 1' })); expect(option('Option A 1')).toBeDisabled();
    fireEvent.click(screen.getByRole('button', { name: 'Назад' })); fireEvent.click(screen.getByRole('button', { name: 'Результати' }));
    await screen.findByRole('heading', { name: 'Тест завершено' }); expect(document.querySelector('.result-ring strong')).toHaveTextContent('100%'); expect(submissions).toBe(1);
    fireEvent.click(screen.getByRole('button', { name: 'Назад' })); await screen.findByRole('slider'); screenIs('random-settings'); expect(screen.getByRole('slider')).toHaveValue('2');
    fireEvent.click(screen.getByRole('button', { name: 'Назад' })); expect(document.querySelector('.format-list')).toBeInTheDocument();
  });
  it('remembers the random entry point while a missing category is selected', async () => {
    localStorage.clear(); render(<App />); fireEvent.click(screen.getByRole('button', { name: 'Випадкові питання' })); await waitFor(()=>screenIs('category-required'));
    fireEvent.click(screen.getByRole('button', { name: 'Кабінет → Категорії' }));
    fireEvent.click(await screen.findByRole('checkbox', { name: 'Категорія B' })); fireEvent.click(screen.getByRole('button', { name: 'Зберегти вибір' }));
    await screen.findByRole('navigation',{name:'Розділи кабінету'});
    fireEvent.click(screen.getByRole('button',{name:'Тести'}));
    await screen.findByRole('slider'); screenIs('random-settings');
    fireEvent.click(await screen.findByRole('button', { name: 'ПОЧАТИ ТЕСТ' })); await screen.findByRole('heading', { name: 'Synthetic question 1?' });
    const call = vi.mocked(fetch).mock.calls.find(([url]) => url === '/api/runs')!;
    expect(JSON.parse(call[1]!.body as string).run_type).toBe('random');
  });
  it('keeps one rating entry and preserves navigation tabs', async () => {
    render(<App />); expect(screen.getByRole('button',{name:/Повторення.*Бета-тестування/})).toBeDisabled();
    expect(screen.queryByRole('button',{name:'Авторський вибір'})).not.toBeInTheDocument();
    expect(screen.getAllByRole('button',{name:'100 найпоширеніших помилок'})).toHaveLength(1);
    for (const tab of ['Теорія']) {
      fireEvent.click(screen.getByRole('button', { name: tab })); expect(await screen.findByRole('heading', { level: 1 })).toHaveTextContent(tab); expect(screen.getByRole('button', { name: /Читати ПДР/ })).toBeInTheDocument();
    }
    fireEvent.click(screen.getByRole('button', { name: 'Кабінет' })); expect(screen.getByText('Розроблено karaiuz')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Тести' })); await screen.findByText('1 тема · 3 запитання');
  });
  it('requires a category and returns directly to the topic list after choosing it', async () => {
    localStorage.clear(); render(<App />); fireEvent.click(screen.getByRole('button', { name: 'За темами' })); await waitFor(()=>screenIs('category-required'));
    expect(screen.queryByRole('button', { name: 'ПОЧАТИ ТЕСТ' })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Кабінет → Категорії' }));
    expect(await screen.findByRole('heading', { name: 'Вибір категорії' })).toBeInTheDocument();
    fireEvent.click(await screen.findByRole('checkbox', { name: 'Категорія B' })); fireEvent.click(screen.getByRole('button', { name: 'Зберегти вибір' }));
    await screen.findByRole('navigation',{name:'Розділи кабінету'});
    fireEvent.click(screen.getByRole('button',{name:'Тести'}));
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
    for (const label of ['10', '20']) expect(screen.queryByRole('button', { name: label })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Усі' })); expect(screen.getByRole('slider')).toHaveValue('3');
    fireEvent.click(screen.getByRole('button', { name: 'Назад' })); expect(screen.getByRole('textbox', { name: 'Знайти тему' })).toHaveValue('Synthetic');
    expect(window.scrollTo).toHaveBeenCalledWith({ top: 0, behavior: 'auto' });
  });
  it('defaults to twenty or to all available questions after filtering', async () => {
    const original = vi.mocked(fetch).getMockImplementation()!;
    vi.mocked(fetch).mockImplementation((url, init) => String(url).startsWith('/api/me/topics') ? ok([{ id: 7, code: '99', title: 'Synthetic topic', question_count: 25, answered_unique: 0, progress_percent: 0, correct_answers: 0, incorrect_answers: 0, filter_counts: { all: 25, mistakes: 5, new: 25, correct: 0, saved: 0 } }]) : original(url, init));
    await openSettings(); expect(screen.getByRole('slider')).toHaveValue('20'); expect(screen.getByRole('button', { name: '20' })).toHaveAttribute('aria-pressed', 'true');
    fireEvent.click(screen.getByRole('radio', { name: 'Мої помилки' })); expect(screen.getByRole('slider')).toHaveValue('5'); expect(screen.getByRole('button', { name: 'Усі' })).toHaveAttribute('aria-pressed', 'true');
  });
  it('uses the slider for one launch and restores the default for the next', async () => {
    await openSettings();
    fireEvent.change(screen.getByRole('slider'), { target: { value: '2' } });
    vi.mocked(fetch).mockClear();
    fireEvent.click(screen.getByRole('button', { name: 'ПОЧАТИ ТЕСТ' }));
    await screen.findByRole('heading', { name: 'Synthetic question 1?' });
    const launch = vi.mocked(fetch).mock.calls.find(([url]) => url === '/api/runs');
    expect(JSON.parse(String(launch?.[1]?.body))).toMatchObject({ topic_id: 7, size: 2 });
    fireEvent.click(screen.getByRole('button', { name: 'Завершити тест' }));
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Результати' }));
    await screen.findByRole('heading', { name: 'Тест завершено' });
    fireEvent.click(screen.getByRole('button', { name: 'Назад' }));
    expect(screen.getByRole('slider')).toHaveValue('3');
    expect(vi.mocked(fetch).mock.calls.some(([url, init]) => url === '/api/me/preferences' && init?.method === 'PATCH')).toBe(false);
  });
  it('enables persistent history filters and updates the available quantity', async () => {
    await openSettings(); expect(screen.getByRole('radio', { name: 'Усі' })).toBeChecked();
    expect(screen.getByRole('radio', { name: /Мої помилки/ })).toBeEnabled(); fireEvent.click(screen.getByRole('radio', { name: /Мої помилки/ })); expect(screen.getByRole('button', { name: 'ПОЧАТИ ТЕСТ' })).toBeDisabled(); expect(screen.getByRole('slider')).toHaveAttribute('max', '0'); expect(screen.getByRole('slider')).toHaveValue('0'); fireEvent.click(screen.getByRole('radio', { name: /Нові/ })); expect(screen.getByRole('button', { name: 'ПОЧАТИ ТЕСТ' })).toBeEnabled();
    expect(screen.getByText(/Правильно розв’язано 0 із 3/)).toBeInTheDocument();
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
    fireEvent.click(screen.getByRole('button', { name: 'Назад' })); fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Вийти' })); await screen.findByRole('heading', { name: 'Тести за темами' }); screenIs('topics');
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
    await begin(); fireEvent.click(screen.getByRole('button', { name: 'Кабінет' })); fireEvent.click(await screen.findByRole('button', { name: 'Категорії' }));
    fireEvent.click(screen.getByRole('checkbox', { name: 'Категорія A' })); fireEvent.click(screen.getByRole('button', { name: 'Зберегти вибір' }));
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Продовжити тест' })); expect(localStorage.getItem('pdr:categories:v1')).toBe('["B"]');
    fireEvent.click(screen.getByRole('button', { name: 'Зберегти вибір' })); fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Змінити категорії' }));
    await waitFor(()=>expect(localStorage.getItem('pdr:categories:v1')).toBe('["A","B"]')); fireEvent.click(screen.getByRole('button', { name: 'Тести' })); await screen.findByRole('heading', { name: 'Тести за темами' }); screenIs('topics');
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
    fireEvent.click(screen.getByRole('button', { name: 'Закладки' })); screenIs('saved');
    await screen.findByText('Збережених питань за цими фільтрами немає');
    fireEvent.change(screen.getByRole('combobox', { name: 'Фільтр за темою' }), { target: { value: '7' } });
    await waitFor(() => expect(vi.mocked(fetch).mock.calls.some(([url]) => String(url).includes('selection_filter=saved') && String(url).includes('topic_id=7'))).toBe(true));
  });
});
