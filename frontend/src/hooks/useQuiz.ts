import { useEffect, useRef, useState } from 'react';
import { categoryQuery, createRun, fetchRun, finishRun, personal, setBookmark, submitAnswer } from '../api';
import type { AnswerResult, CategoryCode, PracticeLaunch, Question, QuestionFilter, RunType, SearchSpec, ServerRun, Session, TestSize, Topic } from '../types';
import { practiceLabels } from '../learningAnalyticsLabels';

type QuizTransport={read:typeof fetchRun;answer:typeof submitAnswer;finish:typeof finishRun};
const standardTransport={read:fetchRun,answer:submitAnswer,finish:finishRun};

export function useQuiz(transport:QuizTransport=standardTransport) {
  const [session, setSession] = useState<Session | null>(null);
  const [starting, setStarting] = useState(false);
  const [pending, setPending] = useState<number | null>(null);
  const [error, setError] = useState('');
  const generation = useRef(0); const lock = useRef(false); const load = useRef<AbortController | null>(null);
  const attempts = useRef<Record<number, { id: string; ordinal: number }>>({});
  const [bookmarkPending, setBookmarkPending] = useState(false);
  const serverClosed = useRef(false);
  const positionWrites = useRef<Promise<void>>(Promise.resolve());
  const positionVersion = useRef(0);
  const [questionLoading,setQuestionLoading]=useState(false);const [questionRetry,setQuestionRetry]=useState(0);
  useEffect(() => { setError(''); }, [session?.index, session?.startedAt]);
  useEffect(() => () => load.current?.abort(), []);
  const unloaded=session?.questions[session.index]?.loaded===false;
  useEffect(()=>{
    if(!session||!unloaded||session.finished){setQuestionLoading(false);return;}
    const controller=new AbortController();const token=generation.current;setQuestionLoading(true);setError('');
    void transport.read(session.runId,Math.floor(session.index/20)+1,controller.signal).then(run=>{
      if(controller.signal.aborted||token!==generation.current)return;
      if(run.question_ids?.join(',')!==session.questions.map(q=>q.id).join(','))throw Error('Склад пошукового тесту змінився');
      const loaded=new Map(run.questions.map(q=>[q.id,{...q,loaded:true}]));
      setSession(s=>s&&({...s,questions:s.questions.map(q=>loaded.get(q.id)||q),answers:{...s.answers,...Object.fromEntries(run.answers.map(a=>[a.question_id,a]))}}));
    }).catch(e=>{if(!controller.signal.aborted)setError((e as Error).message);}).finally(()=>{if(!controller.signal.aborted)setQuestionLoading(false);});
    return()=>controller.abort();
  },[session?.runId,session?.index,session?.finished,unloaded,questionRetry]);

  async function start(topic: Topic, size: TestSize, categories: CategoryCode[] = [], filter: QuestionFilter = 'all', questionIds?: number[], runType: RunType = 'standard',search?:SearchSpec, launch?:PracticeLaunch,
    loadRun?:(signal:AbortSignal)=>Promise<ServerRun>,restore=false) {
    if (!categories.length && !loadRun) { setError('Оберіть категорію перед початком тесту.'); return false; }
    load.current?.abort(); const controller = new AbortController(); load.current = controller;
    const token = ++generation.current; setStarting(true); setError('');
    try {
      const run = await (loadRun?loadRun(controller.signal):createRun(topic, size, categories, filter, crypto.randomUUID(), controller.signal, questionIds, runType,search,launch?.source));
      if(restore&&(run.mode!=='practice'||!run.study_source||run.finished_at))throw Error('Незавершений тест не знайдено.');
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
      positionWrites.current = Promise.resolve();
      serverClosed.current = false;
      const answers=Object.fromEntries(run.answers.map(a => [a.question_id, a]));
      const stored=run.review_position;
      const firstUnanswered=questions.findIndex(question=>!answers[question.id]);
      const index=!launch?.reviewLessonId&&stored!==undefined&&questions[stored]&&(!answers[questions[stored].id]||firstUnanswered<0)?
        stored:loadRun?firstUnanswered:0;
      const context=restore?{source:run.study_source!,scrollY:0}:launch?.reviewLessonId?
        {...launch,reviewProgress:run.review_progress,reviewTimingAllowed:run.review_timing_allowed}:launch;
      const heading=restore?{...(run.study_topic??{id:0,code:'',title:practiceLabels[run.study_source!]}),
        question_count:questions.length}:topic;
      setSession({ launch:context, topic:heading, questions, size, startedAt: Date.parse(run.started_at), index: index<0?questions.length-1:index, answers, finished: false, categories: [...(loadRun?run.category_codes:categories)], runId: run.id, filter:restore?run.selection_filter:filter, runType: run.run_type });
      setPending(null); lock.current = false; return true;
    } catch (e) {
      if (!controller.signal.aborted && generation.current === token) setError(e instanceof Error ? e.message : 'Не вдалося почати тест.');
      return false;
    } finally { if (generation.current === token) setStarting(false); }
  }
  function resume(id:string){
    return start({id:0,code:'',title:'',question_count:0},'all',[],'all',undefined,'standard',undefined,undefined,
      signal=>transport.read(id,undefined,signal),true);
  }
  async function answer(ordinal: number) {
    if (!session || session.finished || lock.current) return;
    if (serverClosed.current) { setError('Сесію вже завершено. Повторіть перехід до результатів або вихід.'); return; }
    const question = session.questions[session.index]; if (question.loaded===false||session.answers[question.id]) return;
    if (!attempts.current[question.id]) attempts.current[question.id] = { id: crypto.randomUUID(), ordinal };
    const attempt = attempts.current[question.id];
    if (attempt.ordinal !== ordinal) { setError('Повторіть попередній вибір: його збереження ще не підтверджено.'); return; }
    const token = generation.current; lock.current = true; setPending(ordinal); setError('');
    try {
      const demo=session.launch?.reviewDemo;
      const result = demo?await personal<AnswerResult>(`/api/account/review/demo/${demo}/answer?`+categoryQuery(session.categories),{
        method:'POST',body:JSON.stringify({question_id:question.id,ordinal})
      }):await transport.answer(question, ordinal, undefined, session.categories, session.runId, attempt.id);
      if (generation.current === token) {setSession(previous => previous && ({ ...previous, answers: { ...previous.answers, [question.id]: result } }));return result;}
    } catch (e) { if (generation.current === token) setError(e instanceof Error ? e.message : 'Не вдалося перевірити відповідь.'); }
    finally { if (generation.current === token) { lock.current = false; setPending(null); } }
  }
  async function writePosition(planId:string,position:number) {
    await personal(`/api/account/review/plans/${planId}/position`,{method:'PUT',keepalive:true,body:JSON.stringify({position})});
  }
  function go(index: number) {
    if(!session||lock.current)return;
    const position=Math.max(0,Math.min(index,session.questions.length-1));
    setSession(s=>s&&({...s,index:position}));
    const planId=session.launch?.reviewPlanId;
    if(!planId||position===session.index)return;
    const token=generation.current,version=++positionVersion.current;
    positionWrites.current=positionWrites.current.then(async()=>{
      if(generation.current!==token||version!==positionVersion.current)return;
      try{await writePosition(planId,position);}
      catch(e){if(generation.current===token&&version===positionVersion.current)setError((e as Error).message);}
    });
  }
  async function saveReview() {
    if(!session||lock.current)return false;
    const planId=session.launch?.reviewPlanId;
    if(!planId)return !!session.launch?.reviewDemo;
    const token=generation.current;
    lock.current=true;setPending(-1);setError('');
    try{
      for(const question of session.questions){
        const attempt=attempts.current[question.id];
        if(!attempt||session.answers[question.id])continue;
        const result=await transport.answer(question,attempt.ordinal,undefined,session.categories,session.runId,attempt.id);
        if(generation.current!==token)return false;
        setSession(value=>value&&({...value,answers:{...value.answers,[question.id]:result}}));
      }
      await positionWrites.current;
      if(generation.current!==token)return false;
      await writePosition(planId,session.index);
      return generation.current===token;
    }catch(e){if(generation.current===token)setError((e as Error).message);return false;}
    finally{if(generation.current===token){lock.current=false;setPending(null);}}
  }
  async function finish() {
    if (!session || lock.current) return false;
    if(session.launch?.source==='adaptive'&&session.questions.some(q=>!session.answers[q.id]))return false;
    if(session.launch?.reviewDemo){setSession(s=>s&&({...s,finished:true}));return true;}
    const token = generation.current; lock.current = true; setPending(-1); setError('');
    try {
      const finished=await transport.finish(session.runId); if (generation.current !== token) return false; serverClosed.current = true;
      const stored = await transport.read(session.runId);
      if (generation.current !== token) return false;
      if (stored.id !== session.runId || (stored.question_ids||stored.questions.map(q => q.id)).join(',') !== session.questions.map(q => q.id).join(',')) throw Error('Збережений тест не відповідає поточному проходженню.');
      setSession(s => s && ({ ...s, answers: Object.fromEntries(stored.answers.map(a => [a.question_id, a])), finished: true, review:finished.review })); return true;
    }
    catch (e) { if (generation.current === token) setError(e instanceof Error ? e.message : 'Не вдалося завершити тест.'); return false; }
    finally { if (generation.current === token) { lock.current = false; setPending(null); } }
  }
  async function bookmark() {
    if (!session || bookmarkPending || session.launch?.reviewDemo) return;
    const question = session.questions[session.index]; const token = generation.current; setBookmarkPending(true); setError('');
    try { const saved = await setBookmark(question.id, !question.bookmarked, session.categories); if (generation.current === token) setSession(s => s && ({ ...s, questions: s.questions.map(q => q.id === question.id ? { ...q, bookmarked: saved.bookmarked } : q) })); }
    catch (e) { if (generation.current === token) setError(e instanceof Error ? e.message : 'Не вдалося змінити закладку.'); }
    finally { setBookmarkPending(false); }
  }
  function cancelStart() { load.current?.abort(); generation.current++; setStarting(false); setError(''); }
  function clear() { load.current?.abort(); generation.current++; lock.current = false; setSession(null); setStarting(false); setPending(null); setError(''); }
  return { session, starting, pending, error, start, resume, answer, go, finish, saveReview, clear, cancelStart, bookmark, bookmarkPending,questionLoading,retryQuestion:()=>setQuestionRetry(n=>n+1) };
}
