import { useEffect, useRef, useState } from 'react';
import { createRun, fetchRun, finishRun, setBookmark, submitAnswer } from '../api';
import type { CategoryCode, PracticeLaunch, Question, QuestionFilter, RunType, SearchSpec, Session, TestSize, Topic } from '../types';

export function useQuiz() {
  const [session, setSession] = useState<Session | null>(null);
  const [starting, setStarting] = useState(false);
  const [pending, setPending] = useState<number | null>(null);
  const [error, setError] = useState('');
  const generation = useRef(0); const lock = useRef(false); const load = useRef<AbortController | null>(null);
  const displayedAt = useRef(Date.now());
  const attempts = useRef<Record<number, { id: string; ordinal: number; elapsed: number }>>({});
  const [bookmarkPending, setBookmarkPending] = useState(false);
  const serverClosed = useRef(false);
  const [questionLoading,setQuestionLoading]=useState(false);const [questionRetry,setQuestionRetry]=useState(0);
  useEffect(() => { displayedAt.current = Date.now(); setError(''); }, [session?.index, session?.startedAt]);
  useEffect(() => () => load.current?.abort(), []);
  const unloaded=session?.questions[session.index]?.loaded===false;
  useEffect(()=>{
    if(!session||!unloaded||session.finished){setQuestionLoading(false);return;}
    const controller=new AbortController();const token=generation.current;setQuestionLoading(true);setError('');
    void fetchRun(session.runId,Math.floor(session.index/20)+1,controller.signal).then(run=>{
      if(controller.signal.aborted||token!==generation.current)return;
      if(run.question_ids?.join(',')!==session.questions.map(q=>q.id).join(','))throw Error('Склад пошукового тесту змінився');
      const loaded=new Map(run.questions.map(q=>[q.id,{...q,loaded:true}]));
      setSession(s=>s&&({...s,questions:s.questions.map(q=>loaded.get(q.id)||q),answers:{...s.answers,...Object.fromEntries(run.answers.map(a=>[a.question_id,a]))}}));
    }).catch(e=>{if(!controller.signal.aborted)setError((e as Error).message);}).finally(()=>{if(!controller.signal.aborted)setQuestionLoading(false);});
    return()=>controller.abort();
  },[session?.runId,session?.index,session?.finished,unloaded,questionRetry]);

  async function start(topic: Topic, size: TestSize, categories: CategoryCode[] = [], filter: QuestionFilter = 'all', questionIds?: number[], runType: RunType = 'standard',search?:SearchSpec, launch?:PracticeLaunch) {
    if (!categories.length) { setError('Оберіть категорію перед початком тесту.'); return false; }
    load.current?.abort(); const controller = new AbortController(); load.current = controller;
    const token = ++generation.current; setStarting(true); setError('');
    try {
      const run = await createRun(topic, size, categories, filter, crypto.randomUUID(), controller.signal, questionIds, runType,search);
      let questions=run.questions;
      if(run.question_ids){
        const loaded=new Map(questions.map(q=>[q.id,{...q,loaded:true}]));
        if(questions.some(q=>!run.question_ids!.includes(q.id)))throw Error('Неповний набір запитань');
        // Unloaded entries carry real server IDs only and are never rendered as
        // question content. The same carousel and answer mechanism are reused.
        questions=run.question_ids.map(id=>loaded.get(id)||({id,topic_id:0,source_key:'',body:'',options:[],images:[],loaded:false} as Question));
      }
      if (!questions.length || new Set(questions.map(q => q.id)).size !== questions.length) throw Error('Неповний набір запитань. Спробуйте ще раз.');
      if (generation.current !== token) return false;
      attempts.current = {};
      serverClosed.current = false;
      setSession({ launch, topic, questions, size, startedAt: Date.parse(run.started_at), index: 0, answers: Object.fromEntries(run.answers.map(a => [a.question_id, a])), finished: false, categories: [...categories], runId: run.id, filter, runType: run.run_type });
      setPending(null); lock.current = false; return true;
    } catch (e) {
      if (!controller.signal.aborted && generation.current === token) setError(e instanceof Error ? e.message : 'Не вдалося почати тест.');
      return false;
    } finally { if (generation.current === token) setStarting(false); }
  }
  async function answer(ordinal: number) {
    if (!session || session.finished || lock.current) return;
    if (serverClosed.current) { setError('Сесію вже завершено. Повторіть перехід до результатів або вихід.'); return; }
    const question = session.questions[session.index]; if (question.loaded===false||session.answers[question.id]) return;
    if (!attempts.current[question.id]) attempts.current[question.id] = { id: crypto.randomUUID(), ordinal, elapsed: Date.now() - displayedAt.current };
    const attempt = attempts.current[question.id];
    if (attempt.ordinal !== ordinal) { setError('Повторіть попередній вибір: його збереження ще не підтверджено.'); return; }
    const token = generation.current; lock.current = true; setPending(ordinal); setError('');
    try {
      const result = await submitAnswer(question, ordinal, attempt.elapsed, session.categories, session.runId, attempt.id);
      if (generation.current === token) {setSession(previous => previous && ({ ...previous, answers: { ...previous.answers, [question.id]: result } }));return result;}
    } catch (e) { if (generation.current === token) setError(e instanceof Error ? e.message : 'Не вдалося перевірити відповідь.'); }
    finally { if (generation.current === token) { lock.current = false; setPending(null); } }
  }
  function go(index: number) { if (!lock.current) setSession(s => s && ({ ...s, index: Math.max(0, Math.min(index, s.questions.length - 1)) })); }
  async function finish() {
    if (!session || lock.current) return false;
    const token = generation.current; lock.current = true; setPending(-1); setError('');
    try {
      await finishRun(session.runId); if (generation.current !== token) return false; serverClosed.current = true;
      const stored = await fetchRun(session.runId);
      if (generation.current !== token) return false;
      if (stored.id !== session.runId || (stored.question_ids||stored.questions.map(q => q.id)).join(',') !== session.questions.map(q => q.id).join(',')) throw Error('Збережений тест не відповідає поточному проходженню.');
      setSession(s => s && ({ ...s, answers: Object.fromEntries(stored.answers.map(a => [a.question_id, a])), finished: true })); return true;
    }
    catch (e) { if (generation.current === token) setError(e instanceof Error ? e.message : 'Не вдалося завершити тест.'); return false; }
    finally { if (generation.current === token) { lock.current = false; setPending(null); } }
  }
  async function bookmark() {
    if (!session || bookmarkPending) return;
    const question = session.questions[session.index]; const token = generation.current; setBookmarkPending(true); setError('');
    try { const saved = await setBookmark(question.id, !question.bookmarked, session.categories); if (generation.current === token) setSession(s => s && ({ ...s, questions: s.questions.map(q => q.id === question.id ? { ...q, bookmarked: saved.bookmarked } : q) })); }
    catch (e) { if (generation.current === token) setError(e instanceof Error ? e.message : 'Не вдалося змінити закладку.'); }
    finally { setBookmarkPending(false); }
  }
  function cancelStart() { load.current?.abort(); generation.current++; setStarting(false); setError(''); }
  function clear() { load.current?.abort(); generation.current++; lock.current = false; setSession(null); setStarting(false); setPending(null); setError(''); }
  return { session, starting, pending, error, start, answer, go, finish, clear, cancelStart, bookmark, bookmarkPending,questionLoading,retryQuestion:()=>setQuestionRetry(n=>n+1) };
}
