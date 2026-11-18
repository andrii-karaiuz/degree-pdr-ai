import { useCallback, useEffect, useRef, useState } from 'react';
import { fetchCurrentExam, fetchExam, fetchExamHistory, fetchExamOptions, finishExam, setBookmark, startExam, submitAnswer } from '../api';
import type { CategoryCode, ExamAttempt, ExamHistoryItem, ExamOptions } from '../types';

const LAST = 'pdr:exam:last:v1';
export const EXAM_OPEN = 'pdr:exam:open:v1';
function saved(key: string) { try { return localStorage.getItem(key); } catch { return null; } }
function save(key: string, value: string | null) { try { if (value === null) localStorage.removeItem(key); else localStorage.setItem(key, value); } catch { /* Server state remains authoritative. */ } }
export function examWasOpen() { return saved(EXAM_OPEN) === '1'; }
export function rememberExamTab(open: boolean) { save(EXAM_OPEN, open ? '1' : null); }
export function formatExamTime(seconds: number) { const value = Math.max(0, Math.floor(seconds)); return `${Math.floor(value / 60).toString().padStart(2, '0')}:${(value % 60).toString().padStart(2, '0')}`; }

export function useExam() {
  const [attempt, setAttempt] = useState<ExamAttempt | null>(null), [options, setOptions] = useState<ExamOptions | null>(null), [history, setHistory] = useState<ExamHistoryItem[]>([]);
  const [loading, setLoading] = useState(true), [busy, setBusy] = useState(false), [error, setError] = useState(''), [index, setIndex] = useState(0), [tick, setTick] = useState(performance.now());
  const [reload, setReload] = useState(0);
  const current = useRef<ExamAttempt | null>(null), alive = useRef(true), locked = useRef(false), polling = useRef(false), revision = useRef(0);
  const clock = useRef({ at: performance.now(), seconds: 0 }), pendingStart = useRef<{ category: CategoryCode; key: string } | null>(null), choices = useRef<Record<string, { key: string; ordinal: number }>>({});
  const shownAt = useRef(performance.now());
  const apply = useCallback((value: ExamAttempt) => {
    if (!alive.current) return;
    if (value.mode !== 'exam' || value.questions.length !== 20 || new Set(value.questions.map(q => q.id)).size !== 20) throw Error('Сервер повернув некоректний білет.');
    if (current.current?.id === value.id && current.current.questions.map(q => q.id).join(',') !== value.questions.map(q => q.id).join(',')) throw Error('Набір запитань іспиту змінився.');
    if (current.current?.id !== value.id) { choices.current = {}; setIndex(Math.max(0, Math.min(19, Number(saved(`pdr:exam:index:${value.id}`)) || 0))); }
    current.current = value; clock.current = { at: performance.now(), seconds: Math.max(0, (Date.parse(value.exam.deadline_at) - Date.parse(value.exam.server_now)) / 1000) };
    setAttempt(value); setTick(performance.now()); save(LAST, value.id);
  }, []);
  const refreshHistory = useCallback(async () => { try { const data = await fetchExamHistory(); if (alive.current) setHistory(data); } catch { /* A history error must not reset an active exam. */ } }, []);
  const refresh = useCallback(async () => {
    const run = current.current; if (!run || locked.current || polling.current) return;
    const version = revision.current; polling.current = true;
    try { const data = await fetchExam(run.id); if (alive.current && version === revision.current) { apply(data); setError(''); } }
    catch (e) { if (alive.current && version === revision.current) setError(e instanceof Error ? e.message : 'Не вдалося синхронізувати іспит.'); }
    finally { polling.current = false; }
  }, [apply]);
  useEffect(() => {
    alive.current = true; const controller = new AbortController(); setLoading(true); setError('');
    (async () => {
      try {
        const [config, active, past] = await Promise.allSettled([fetchExamOptions(controller.signal), fetchCurrentExam(controller.signal), fetchExamHistory(controller.signal)]);
        if (controller.signal.aborted) return;
        if (past.status === 'fulfilled') setHistory(past.value);
        if (active.status === 'rejected') { setOptions(null); throw active.reason; }
        if (config.status === 'fulfilled') setOptions(config.value);
        else setError(config.reason instanceof Error ? config.reason.message : 'Не вдалося завантажити налаштування.');
        if (active.value) apply(active.value);
        else { const id = saved(LAST); if (id) { try { const previous = await fetchExam(id, controller.signal); if (!controller.signal.aborted) apply(previous); } catch { if (!controller.signal.aborted) save(LAST, null); } } }
      } catch (e) { if (!controller.signal.aborted) setError(e instanceof Error ? e.message : 'Не вдалося відновити іспит.'); }
      finally { if (!controller.signal.aborted) setLoading(false); }
    })();
    return () => { alive.current = false; controller.abort(); revision.current++; };
  }, [apply, reload]);
  useEffect(() => { shownAt.current = performance.now(); }, [attempt?.id, index]);
  useEffect(() => {
    if (attempt?.exam.status !== 'active') return;
    const timer = window.setInterval(() => setTick(performance.now()), 250), poll = window.setInterval(() => void refresh(), 2500);
    const visible = () => { if (document.visibilityState === 'visible') void refresh(); };
    window.addEventListener('focus', refresh); document.addEventListener('visibilitychange', visible);
    return () => { clearInterval(timer); clearInterval(poll); window.removeEventListener('focus', refresh); document.removeEventListener('visibilitychange', visible); };
  }, [attempt?.id, attempt?.exam.status, refresh]);
  useEffect(() => { if (attempt && attempt.exam.status !== 'active') void refreshHistory(); }, [attempt?.id, attempt?.exam.status, refreshHistory]);
  const remaining = attempt?.exam.status === 'active' ? Math.max(0, Math.ceil(clock.current.seconds - (tick - clock.current.at) / 1000)) : 0;
  useEffect(() => { if (attempt?.exam.status === 'active' && remaining === 0) void refresh(); }, [remaining, attempt?.exam.status, refresh]);
  async function begin(category: CategoryCode) {
    if (locked.current) return; locked.current = true; revision.current++; setBusy(true); setError('');
    if (pendingStart.current?.category !== category) pendingStart.current = { category, key: crypto.randomUUID() };
    try { const data = await startExam(category, pendingStart.current.key); apply(data); pendingStart.current = null; }
    catch (e) { try { const active = await fetchCurrentExam(); if (active) { apply(active); pendingStart.current = null; } else if (alive.current) setError(e instanceof Error ? e.message : 'Не вдалося почати іспит.'); } catch { if (alive.current) setError(e instanceof Error ? e.message : 'Не вдалося почати іспит.'); } }
    finally { locked.current = false; if (alive.current) setBusy(false); }
  }
  async function answer(ordinal: number) {
    const run = current.current; if (!run || run.exam.status !== 'active' || locked.current) return;
    const question = run.questions[index]; if (run.answers.some(a => a.question_id === question.id)) return;
    const prior = choices.current[question.id]; if (prior && prior.ordinal !== ordinal) { setError('Повторіть попередній вибір: збереження ще не підтверджено.'); return; }
    const choice = prior || { key: crypto.randomUUID(), ordinal }; choices.current[question.id] = choice;
    locked.current = true; revision.current++; setBusy(true); setError('');
    try { await submitAnswer(question, ordinal, performance.now() - shownAt.current, [run.exam.category_code], run.id, choice.key, 'exam'); apply(await fetchExam(run.id)); }
    catch (e) { if (alive.current) setError(e instanceof Error ? e.message : 'Не вдалося зберегти відповідь.'); try { apply(await fetchExam(run.id)); } catch { /* Keep the pinned retry key and selected ordinal. */ } }
    finally { locked.current = false; if (alive.current) setBusy(false); }
  }
  async function finish() {
    const run = current.current; if (!run || locked.current) return false;
    locked.current = true; revision.current++; setBusy(true); setError('');
    try { apply(await finishExam(run.id)); return true; }
    catch (e) { try { const result = await fetchExam(run.id); apply(result); if (result.exam.status !== 'active') return true; } catch { /* Retrying finish is safe. */ } if (alive.current) setError(e instanceof Error ? e.message : 'Не вдалося завершити іспит.'); return false; }
    finally { locked.current = false; if (alive.current) setBusy(false); }
  }
  async function bookmark() {
    const run = current.current; if (!run || locked.current) return; locked.current = true; revision.current++; setBusy(true);
    try { const q = run.questions[index]; await setBookmark(q.id, !q.bookmarked, [run.exam.category_code]); apply(await fetchExam(run.id)); }
    catch (e) { if (alive.current) setError(e instanceof Error ? e.message : 'Не вдалося зберегти закладку.'); }
    finally { locked.current = false; if (alive.current) setBusy(false); }
  }
  function go(position: number) { if (!locked.current && current.current) { const next = Math.max(0, Math.min(19, position)); setIndex(next); save(`pdr:exam:index:${current.current.id}`, String(next)); } }
  function reset() { revision.current++; current.current = null; setAttempt(null); setIndex(0); setError(''); save(LAST, null); void refreshHistory(); }
  async function openPast(id: string) { if (locked.current) return; locked.current = true; revision.current++; setBusy(true); try { apply(await fetchExam(id)); } catch (e) { setError(e instanceof Error ? e.message : 'Не вдалося відкрити іспит.'); } finally { locked.current = false; if (alive.current) setBusy(false); } }
  function retryLoad() { if (!locked.current) setReload(value => value + 1); }
  return { attempt, options, history, loading, busy, error, index, remaining, begin, answer, finish, bookmark, go, reset, openPast, refresh, retryLoad };
}
