import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { categoryQuery,ensureSession,fetchPersonalTopics,hasLearningAccess,personal,searchQuestions } from './api';
import { Layout } from './components/Layout';
import type { Tab, TestProgress } from './components/Layout';
import { TestFormats } from './components/TestFormats';
import { TopicPicker } from './components/TopicPicker';
import { availableQuestionCount, questionCount, TestSettings } from './components/TestSettings';
import { RandomSettings } from './components/RandomSettings';
import { CategoryRequired } from './components/CategoryRequired';
import { QuestionCollection } from './components/QuestionCollection';
import { DifficultQuestions } from './components/DifficultQuestions';
import { ExamPage } from './components/ExamPage';
import { Quiz } from './components/Quiz';
import { Results } from './components/Results';
import { CompletedPractice } from './components/CompletedPractice';
import type { CompletedLocation } from './components/CompletedPractice';
import { PersonalReview, ruleTitle } from './components/PersonalReview';
import type { ReviewBlock,ReviewLocation } from './components/PersonalReview';
import { TheoryPage } from './components/TheoryPage';
import { ConfirmDialog, Loading, Notice } from './components/Shared';
import { SettingsPage } from './components/SettingsPage';
import { AccountAdmin } from './components/AccountAdmin';
import { QuestionSearch } from './components/QuestionSearch';
import { questionFromHash } from './questionLinks';
import type { SearchState } from './components/QuestionSearch';
import { usePreferences } from './hooks/usePreferences';
import {StudyEntry} from './components/StudyEntry';
import { useQuiz } from './hooks/useQuiz';
import { questionProgress, useProgressStatistics } from './hooks/useProgressStatistics';
import type { AccountAccess } from './api';
import type { CategoryCode, PracticeLaunch, PracticeSource, Question, QuestionFilter, SearchSpec, ServerRun, TestSize, Topic } from './types';
import { CATEGORY_CODES } from './types';
import { randomPool } from './random';
import { examWasOpen, rememberExamTab } from './hooks/useExam';
import type { ClearResult } from './preferences';
import {ruleLink} from './theory';
import { NotificationHistory, useNotifications } from './components/Notifications';
import { LearningCapture } from './hooks/useSessionInteractions';
import { accountCall } from './accountApi';
import { ProInterest, ProOfferSpot } from './components/ProInterest';
import { SchoolAccessNotice } from './components/SchoolAccessNotice';
import './learning-interactions.css';

type Screen = 'formats' | 'category-required' | 'topics' | 'settings' | 'random-settings' | 'quiz' | 'results' | 'mistakes' | 'saved' | 'difficult' | 'author' | 'search' | 'adaptive';
type Page = Tab | 'Адмінпанель' | 'Сповіщення';
const isAdminRoute=(hash:string)=>hash==='#admin'||hash.startsWith('#admin/');
const reviewRoute=/^#tests\/review(?:\/(demo))?(?:\/([1-9]\d*)(?:\/(quiz|video|result))?)?$/;
const lessonRoute=/^#tests\/review\/lesson\/([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})$/i;
const sectionReviewRoute=/^#tests\/review\/section\/([1-9]\d*)$/;
const practiceRoute=/^#tests\/practice\/([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})$/i;
const completedRoute=/^#tests\/history(?:\/([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})(\/review)?)?$/i;
function completedFromHash():CompletedLocation|null{
  const match=completedRoute.exec(location.hash);
  return match?{id:match[1],review:!!match[2]}:null;
}
const completedHash=(route:CompletedLocation)=>'#tests/history'+(route.id?'/'+route.id+(route.review?'/review':''):'');
function reviewFromHash():ReviewLocation {
  const lesson=lessonRoute.exec(location.hash)?.[1];
  const section=Number(sectionReviewRoute.exec(location.hash)?.[1])||undefined;
  if(lesson||section)return {lesson,section,demo:false,block:null,stage:'rule'};
  const match=reviewRoute.exec(location.hash);
  return {demo:match?.[1]==='demo',block:Number(match?.[2])||null,
    stage:match?.[3]==='quiz'?'quiz':match?.[3]==='result'?'result':'rule'};
}
function reviewHash(route:ReviewLocation){
  if(route.lesson)return '#tests/review/lesson/'+route.lesson;
  if(route.section)return '#tests/review/section/'+route.section;
  return '#tests/review'+(route.demo?'/demo':'')+(route.block?'/'+route.block:'')+(route.stage==='rule'?'':'/'+route.stage);
}
function trainingRoute(hash:string):'topics'|'mistakes'|'formats'|'adaptive'|null {
  if (hash==='#tests/topics') return 'topics';
  if (hash==='#tests/mistakes') return 'mistakes';
  if (reviewRoute.test(hash)||lessonRoute.test(hash)||sectionReviewRoute.test(hash)) return 'adaptive';
  return hash==='#tests'?'formats':null;
}

export default function App({initialAccount}:{initialAccount?:AccountAccess} = {}) {
  const preferences = usePreferences({readOnly:questionFromHash()!==null});
  const [pendingCategories, setPendingCategories] = useState<CategoryCode[] | null>(null);
  const [tab, setTab] = useState<Page>(() => isAdminRoute(location.hash)?'Адмінпанель':location.hash==='#notifications'?'Сповіщення':location.hash.startsWith('#parameters')?'Параметри':questionFromHash()!==null||trainingRoute(location.hash)||practiceRoute.test(location.hash)||completedRoute.test(location.hash)?'Тести':location.hash==='#exam'||examWasOpen()?'Іспит':location.hash.startsWith('#theory')?'Теорія':'Тести');
  const [adminRoute,setAdminRoute]=useState(location.hash);
  const [examGuard, setExamGuard] = useState(false);
  const [examNavigation, setExamNavigation] = useState<Page | 'home' | null>(null);
  const [theoryReturn,setTheoryReturn]=useState<'quiz'|'exam'|'review'|null>(null);
  const [completed,setCompleted]=useState(completedFromHash);
  const completedOrigin=useRef<{id:string;hash:string;tab:Page;isResult:boolean}|null>(null);
  const [examProgress,setExamProgress]=useState<TestProgress>();
  const [directKey,setDirectKey]=useState<string|null>(()=>questionFromHash());
  const [view, setView] = useState<Screen>(()=>questionFromHash()!==null?'search':trainingRoute(location.hash)||'formats');
  const [reviewLocation,setReviewLocation]=useState(reviewFromHash);
  const [openingLesson,setOpeningLesson]=useState(false);
  const [lessonError,setLessonError]=useState('');
  const lessonRequest=useRef<AbortController|null>(null);
  const [accountEntry,setAccountEntry] = useState(0);
  const accountEntrySequence = useRef(0);
  const [account,setAccount] = useState<AccountAccess|undefined>(initialAccount);
  useEffect(()=>{if(initialAccount)setAccount(initialAccount);},[initialAccount]);
  const authenticated=!!account?.authenticated;
  const learningAccess=hasLearningAccess(account);
  const proLocked=authenticated&&!learningAccess;
  const notifications=useNotifications(authenticated,account?.id);
  const [selectedTopic, setSelectedTopic] = useState<Topic | null>(null);
  const [sizes, setSizes] = useState<Partial<Record<number, TestSize>>>({});
  const [filters, setFilters] = useState<Record<number, QuestionFilter>>({});
  const [source, setSource] = useState<PracticeSource>('topic');
  const [searchState,setSearchState]=useState<SearchState>({query:questionFromHash()||'',match:'words',sort:'relevance',filter:'all',page:1,size:20});
  const [searchIntent,setSearchIntent]=useState<{spec:SearchSpec;filter:QuestionFilter;size:TestSize;total:number}|null>(null);
  const [randomSize, setRandomSize] = useState<TestSize>(20);
  const [randomFilter, setRandomFilter] = useState<QuestionFilter>('all');
  const [intent, setIntent] = useState<{ topic: Topic; ids?: number[] } | null>(null);
  const [requestedScreen, setRequestedScreen] = useState<'topics' | 'mistakes' | 'saved' | 'random-settings' | 'difficult' | 'author' | 'search'>(()=>trainingRoute(location.hash)==='mistakes'?'mistakes':'topics');
  const [collections, setCollections] = useState({ mistakes: { topicId: null as number | null, page: 1 }, saved: { topicId: null as number | null, page: 1 } });
  const [query, setQuery] = useState('');
  const [topics, setTopics] = useState<Topic[]>([]);
  const [loading, setLoading] = useState(true);
  const [topicError, setTopicError] = useState('');
  const [retry, setRetry] = useState(0);
  const [statisticsRevision, setStatisticsRevision] = useState(0);
  const progressStats=useProgressStatistics(preferences.categories,statisticsRevision,!preferences.loading,account?.authenticated ? account.id || account.login || 'member' : 'guest');
  const progress=progressStats.data && !progressStats.error ? questionProgress(progressStats.data) : undefined;
  const refreshStatistics = useCallback(() => setStatisticsRevision(n => n + 1), []);
  const [homeExitRequested, setHomeExitRequested] = useState(false);
  const quiz = useQuiz();
  const [resumeId,setResumeId]=useState(()=>practiceRoute.exec(location.hash)?.[1]??null);
  const [latestPractice,setLatestPractice]=useState<string|null>(null);
  const restoring=useRef<string|null>(null);
  useEffect(()=>{
    if(!account?.id||tab!=='Тести'||view!=='formats'||resumeId)return;
    let active=true;
    void accountCall<{id:string}|null>('/practice/current').then(run=>{if(active)setLatestPractice(run?.id??null);})
      .catch(()=>{if(active)setLatestPractice(null);});
    return()=>{active=false;};
  },[account?.id,tab,view,resumeId]);
  useEffect(()=>{
    if(!account?.id||!resumeId||restoring.current===resumeId)return;
    restoring.current=resumeId;
    void quiz.resume(resumeId).then(saved=>{
      restoring.current=null;setResumeId(null);
      if(saved)setView('quiz');
      else{
        if(practiceRoute.test(location.hash))history.replaceState(history.state,'',location.pathname+location.search);
        setLatestPractice(null);
      }
    });
  },[account?.id,resumeId]);
  useLayoutEffect(()=>{
    const session=quiz.session;
    if(view==='quiz'&&session?.launch){
      setSource(session.launch.source);
      if(account?.id&&session.launch.source!=='adaptive'&&questionFromHash()===null&&tab==='Тести'){
        const hash='#tests/practice/'+session.runId;
        if(location.hash!==hash)history.replaceState(history.state,'',hash);
      }
    }else if(!resumeId&&practiceRoute.test(location.hash)){
      history.replaceState(history.state,'',location.pathname+location.search);
    }
  },[tab,view,quiz.session?.runId,account?.id,resumeId]);
  const restoreList=useRef<{screen:Screen;y:number}|null>(null);
  useEffect(()=>{
    let mounted=true;
    void ensureSession().then(session=>{if(mounted)setAccount(session.account);}).catch(()=>{});
    return ()=>{mounted=false;};
  },[]);
  function launchContext(from:PracticeSource):PracticeLaunch{return (view==='quiz'||view==='results')&&quiz.session?.launch?quiz.session.launch:{source:from,scrollY:window.scrollY};}
  useEffect(()=>{
    const restore=restoreList.current;if(!restore||restore.screen!==view)return;
    let frame=0;const deadline=Date.now()+5000;
    function stop(){cancelAnimationFrame(frame);restoreList.current=null;}
    function restorePosition(){
      if(!restore)return;
      if(document.documentElement.scrollHeight-innerHeight>=restore.y||Date.now()>deadline){window.scrollTo({top:restore.y,behavior:'instant'});restoreList.current=null;return;}
      frame=requestAnimationFrame(restorePosition);
    }
    frame=requestAnimationFrame(restorePosition);window.addEventListener('wheel',stop,{once:true});window.addEventListener('touchstart',stop,{once:true});
    return()=>{cancelAnimationFrame(frame);window.removeEventListener('wheel',stop);window.removeEventListener('touchstart',stop);};
  },[view]);
  function returnToLaunch(){
    const context=quiz.session?.launch;
    if(context?.source==='adaptive'){quiz.clear();openReview({block:null,demo:!!context.reviewDemo,stage:'rule'});
      if(!context.reviewDemo)refreshStatistics();return;}
    const destination:Screen=context?context.source==='topic'?'topics':context.source==='random'?'random-settings':context.source:'formats';
    if(questionFromHash()!==null)history.replaceState({},'',location.pathname+location.search);
    setDirectKey(null);if(context)setSource(context.source);restoreList.current={screen:destination,y:context?.scrollY??0};quiz.clear();setView(destination);refreshStatistics();
  }
  async function repeatSession(){
    const session=quiz.session;if(!session)return;
    if(session.runType==='search'&&!searchIntent){openSearch();return;}
    // Replay the exact IDs, even if an answered question has left "mistakes"
    // or the live ranking changed. The original list context stays unchanged.
    if(await quiz.start({...session.topic,question_count:session.questions.length,filter_counts:undefined},'all',session.categories,'all',session.questions.map(q=>q.id),session.runType,session.runType==='search'?searchIntent?.spec:undefined,session.launch))setView('quiz');
  }
  const topic = topics.find(t => t.id === selectedTopic?.id) || selectedTopic;
  const filter = topic ? filters[topic.id] ?? 'all' : 'all';
  const defaultSize:TestSize=preferences.value.question_count==='all'?'all':Number(preferences.value.question_count);
  const size = (topic && sizes[topic.id]) ?? defaultSize;
  const randomTopic = randomPool(topics);
  useEffect(()=>{
    // A fast click must wait for server-owned preferences. An empty device
    // cache does not mean that this profile has no selected categories.
    if(tab==='Тести'&&view==='category-required'&&!preferences.loading&&preferences.categories.length)setView(requestedScreen);
  },[tab,view,preferences.loading,preferences.categories,requestedScreen]);
  useEffect(()=>{const next:TestSize=preferences.value.question_count==='all'?'all':Number(preferences.value.question_count);setSizes({});setRandomSize(next);setSearchState(s=>({...s,size:next}));},[preferences.value.question_count]);
  useEffect(() => {
    function theoryLink() {
      const finished=completedFromHash();
      if(finished){
        if(tab==='Іспит'&&examGuard){setExamNavigation('Тести');return;}
        setCompleted(finished);setTab('Тести');return;
      }
      if(!location.hash.startsWith('#theory'))setCompleted(null);
      const question=questionFromHash();
      const training=trainingRoute(location.hash);
      // Quiz owns its temporary Back-guard history entries. The same question
      // URL must not restart the run or replace the user's original search.
      if(source==='search'&&quiz.session&&(view==='quiz'||view==='results')&&question===quiz.session.questions[quiz.session.index]?.source_key)return;
      if(question!==null){if(tab==='Іспит'&&examGuard)return;setDirectKey(question);setSearchState(state=>({...state,query:question,page:1}));setSource('search');setView('search');setTab('Тести');}
      else if(location.hash.startsWith('#parameters')){if(tab==='Іспит'&&examGuard)setExamNavigation('Параметри');else{setTab('Параметри');}}
      else if(isAdminRoute(location.hash)){setAdminRoute(location.hash);if(tab==='Іспит'&&examGuard)setExamNavigation('Адмінпанель');else setTab('Адмінпанель');}
      else if(location.hash==='#notifications'){if(tab==='Іспит'&&examGuard)setExamNavigation('Сповіщення');else setTab('Сповіщення');}
      else if(location.hash==='#exam'){setTab('Іспит');}
      else if(location.hash.startsWith('#theory')){if(tab==='Іспит'&&examGuard)setExamNavigation('Теорія');else setTab('Теорія');}
      else if(training){
        if(training==='adaptive'){
          if(quiz.session&&!quiz.session.finished&&view==='quiz')return;
          setReviewLocation(reviewFromHash());setTheoryReturn(null);setSource('adaptive');
        }else if(training!=='formats')setRequestedScreen(training);
        if(!quiz.session||quiz.session.finished)setView(training);
        if(tab==='Іспит'&&examGuard)setExamNavigation('Тести');else setTab('Тести');
      }
      else {if(tab==='Теорія'||tab==='Адмінпанель'||tab==='Параметри'||tab==='Сповіщення')setTab('Тести');setDirectKey(null);}
    }
    window.addEventListener('hashchange', theoryLink); window.addEventListener('popstate', theoryLink);
    return () => { window.removeEventListener('hashchange', theoryLink); window.removeEventListener('popstate', theoryLink); };
  }, [tab, examGuard,view,source,quiz.session]);
  useEffect(() => {
    const controller = new AbortController(); setLoading(true); setTopicError(''); setTopics([]);
    fetchPersonalTopics(controller.signal, preferences.categories).then(data => { if (!controller.signal.aborted) setTopics(data); }).catch(e => { if (!controller.signal.aborted) setTopicError(e instanceof Error ? e.message : 'Не вдалося завантажити теми.'); }).finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [retry, preferences.categories, statisticsRevision]);
  useEffect(() => {
    window.scrollTo({ top: 0, behavior: 'auto' });
    const heading = document.querySelector<HTMLElement>('#main-content h1'); heading?.setAttribute('tabindex', '-1'); heading?.focus({ preventScroll: true });
  }, [view, tab, topic?.id]);
  async function start() {
    if(preferences.loading)return;
    if (!preferences.categories.length) { setView('category-required'); return; }
    if (source === 'random') {
      if (topicError) { setView('random-settings'); return; }
      if (!loading && !topicError && await quiz.start(randomTopic, randomSize, preferences.categories, randomFilter, undefined, 'random',undefined,launchContext('random'))) setView('quiz');
      return;
    }
    if(source==='search'&&searchIntent){await startSearch(searchIntent.spec,searchIntent.filter,searchIntent.size,searchIntent.total);return;}
    if (source !== 'topic' && source!=='search' && source!=='adaptive' && intent) { await startCollection(intent.topic, intent.ids, source); return; }
    if (!topic) return;
    const count = questionCount(size, availableQuestionCount(topic, filter));
    if (count > 0 && await quiz.start(topic, count, preferences.categories, filter, undefined, 'standard', undefined, launchContext('topic'))) {
      setSizes(previous => ({ ...previous, [topic.id]: undefined }));
      setView('quiz');
    }
  }
  useEffect(()=>{
    if(directKey===null||tab!=='Тести'||preferences.loading||!preferences.categories.length)return;
    const controller=new AbortController();
    const spec:SearchSpec={query:directKey,match:'words',sort:'relevance'};
    void searchQuestions(spec,searchState.filter,preferences.categories,1,controller.signal).then(async page=>{
      if(controller.signal.aborted)return;
      if(page.items.length===1)await startSearch({...spec,focusId:page.items[0].id},searchState.filter,1,1);
      if(!controller.signal.aborted)setDirectKey(null);
    }).catch(()=>{if(!controller.signal.aborted)setDirectKey(null);});
    return()=>controller.abort();
  },[directKey,tab,preferences.loading,preferences.categories,searchState.filter]);
  function openTopics() { setRequestedScreen('topics'); setSource('topic'); setView(preferences.categories.length ? 'topics' : 'category-required'); }
  function openRandom() { quiz.clear(); setSource('random'); setIntent(null); setRequestedScreen('random-settings'); setView(preferences.categories.length ? 'random-settings' : 'category-required'); }
  function openSearch(){quiz.clear();setSource('search');setRequestedScreen('search');setView('search');}
  async function startSearch(spec:SearchSpec,filter:QuestionFilter,size:TestSize,total:number){
    setSource('search');setSearchIntent({spec,filter,size,total});
    const chosen:Topic={id:0,code:'',title:spec.query.trim()?`Пошук: ${spec.query.trim()}`:'Знайдені запитання',question_count:total,filter_counts:{all:total,new:total,mistakes:total,correct:total,saved:total}};
    if(await quiz.start(chosen,size,preferences.categories,filter,undefined,'search',spec,launchContext('search')))setView('quiz');
  }
  function openCollection(kind: 'mistakes' | 'saved' | 'difficult' | 'author') { quiz.clear(); setRequestedScreen(kind); setSource(kind); setView(kind==='difficult'||kind==='author'||preferences.categories.length?kind:'category-required'); }
  function openReview(route:ReviewLocation={block:null,demo:false,stage:'rule'}){
    if(quiz.starting)quiz.cancelStart();
    const hash=reviewHash(route);
    if(location.hash!==hash)history.pushState({},'',hash);
    setLessonError('');setReviewLocation(route);setSource('adaptive');setView('adaptive');setTab('Тести');
    window.scrollTo({top:0,behavior:'instant'});
  }
  async function beginReviewLesson(section:number){
    if(!learningAccess||lessonRequest.current)return;
    const controller=new AbortController(), originHash=location.hash;
    lessonRequest.current=controller;setOpeningLesson(true);setLessonError('');
    try{
      const {id}=await personal<{id:string}>(`/api/account/review/lessons/${section}/start?`+
        categoryQuery(preferences.categories),{method:'POST',signal:controller.signal});
      if(location.hash===originHash)openReview({lesson:id,block:null,demo:false,stage:'rule'});
    }catch(e){if(location.hash===originHash)setLessonError((e as Error).message);}
    finally{lessonRequest.current=null;setOpeningLesson(false);}
  }
  async function startAdaptive(block:ReviewBlock,demo:boolean) {
    const ids=demo?block.question_ids:block.plan?.question_ids;
    if (!learningAccess||demo&&(!account?.admin||!block.block_id)||!ids?.length)return;
    const review:Topic = {id:0,code:'',title:ruleTitle(block),question_count:ids.length};
    const context:PracticeLaunch={...launchContext('adaptive'),
      reviewPoint:block.locator?{section:block.section_number,locator:block.locator}:undefined,
      reviewRules:block.question_rules?Object.fromEntries(Object.entries(block.question_rules).map(([key,rule])=>
        [key,{section:rule.section_number,locator:rule.locator,title:rule.title}])):undefined,
      reviewDemo:demo?block.block_id??undefined:undefined,reviewPlanId:demo?undefined:block.plan?.id,
      reviewLessonId:demo?undefined:reviewLocation.lesson};
    const load=async(signal:AbortSignal):Promise<ServerRun>=>{
      if(!demo)return personal<ServerRun>(`/api/account/review/plans/${block.plan!.id}/start`,{method:'POST',signal});
      const {questions}=await personal<{questions:Question[]}>(`/api/account/review/demo/${block.block_id}/questions?`+
        categoryQuery(preferences.categories),{signal});
      return {id:crypto.randomUUID(),mode:'practice',run_type:'standard',category_codes:preferences.categories,selection_filter:'all',
        started_at:new Date().toISOString(),finished_at:null,questions,answers:[]};
    };
    if (await quiz.start(review,'all',preferences.categories,'all',undefined,'standard',undefined,context,load)) {
      const route:ReviewLocation=reviewLocation.lesson&&!demo?reviewLocation:{block:block.block_id,demo,stage:'rule'};
      if(location.hash!==reviewHash(route))history.pushState({},'',reviewHash(route));
      setReviewLocation(route);
      setSource('adaptive');
      setView('quiz');
    }
  }
  async function startCollection(chosen: Topic, ids?: number[], origin?: 'mistakes' | 'saved' | 'difficult' | 'author') {
    const kind = origin || (view === 'saved' ? 'saved' : view === 'difficult' ? 'difficult' : view === 'author' ? 'author' : 'mistakes'); setSource(kind); setIntent({ topic: chosen, ids }); setSelectedTopic(chosen);
    if (await quiz.start(chosen, 'all', kind==='difficult'||kind==='author'?[...CATEGORY_CODES]:preferences.categories, kind === 'difficult' || kind === 'author' ? 'all' : kind, ids,'standard',undefined,launchContext(kind))) setView('quiz');
  }
  const collectionPage = useCallback((page: number) => { if (view === 'mistakes' || view === 'saved') setCollections(previous => ({ ...previous, [view]: { ...previous[view], page } })); }, [view]);
  async function applyCategories(codes: CategoryCode[]) {
    const changed = codes.join(',') !== preferences.categories.join(',');
    if(!await preferences.save(codes))return false;
    if (changed) {
      quiz.clear(); setSelectedTopic(null); setQuery(''); setCollections({ mistakes: { topicId: null, page: 1 }, saved: { topicId: null, page: 1 } }); setView(codes.length ? (view==='category-required' || view==='search' ? requestedScreen : 'topics') : 'category-required');
    }
    setSearchState(s=>({...s,page:1}));setPendingCategories(null);
    return true;
  }
  async function changeCategories(codes: CategoryCode[]) {
    if (codes.join(',') !== preferences.categories.join(',') && quiz.session && !quiz.session.finished) {setPendingCategories(codes);return false;}
    return applyCategories(codes);
  }
  function chooseCategories() { if (quiz.starting) quiz.cancelStart(); history.pushState({},'','#parameters/categories'); window.dispatchEvent(new PopStateEvent('popstate')); }
  function changeTab(next: Page) {
    if (tab === 'Іспит' && examGuard && next !== 'Іспит') { setExamNavigation(next); return; }
    if(next==='Адмінпанель' && !isAdminRoute(location.hash)){
      if(tab==='Параметри' && !location.hash.startsWith('#parameters'))history.replaceState({},'','#parameters');
      history.pushState({},'','#admin');
      setAdminRoute('#admin');
    }
    else if(next==='Теорія' && !location.hash.startsWith('#theory'))history.pushState({},'','#theory');
    else if(next==='Параметри'){
      if(location.hash!=='#parameters'){history.pushState({},'','#parameters');window.dispatchEvent(new PopStateEvent('popstate'));}
    }
    else if(next!=='Адмінпанель' && next!=='Теорія' &&
      (isAdminRoute(location.hash)||location.hash.startsWith('#theory')||location.hash.startsWith('#parameters')||location.hash==='#notifications'||location.hash==='#exam'||trainingRoute(location.hash)||completedRoute.test(location.hash))) {
      history.replaceState({},'',location.pathname+location.search);
    }
    if(completed){setCompleted(null);completedOrigin.current=null;if(next==='Тести')setView('formats');}
    if (quiz.starting) quiz.cancelStart();
    rememberExamTab(next === 'Іспит');
    setAccountEntry(0); setTab(next);
  }
  function openAccount() {
    changeTab('Параметри');
    if (tab==='Іспит' && examGuard) return;
    if (!authenticated) {
      history.replaceState({}, '', '#parameters/login');
      window.dispatchEvent(new PopStateEvent('popstate'));
    }
    setAccountEntry(++accountEntrySequence.current);
  }
  function backToSettings() { const from=quiz.session?.launch?.source;if(from!=='topic'&&from!=='random'){returnToLaunch();return;}quiz.clear();setStatisticsRevision(n=>n+1);setView(from==='random'?'random-settings':'settings'); }
  function goHome() { if(isAdminRoute(location.hash)||location.hash.startsWith('#theory')||location.hash.startsWith('#parameters')||location.hash==='#notifications'||location.hash==='#exam'||trainingRoute(location.hash)||completedRoute.test(location.hash)||questionFromHash()!==null)history.replaceState({},'',location.pathname+location.search); setCompleted(null);completedOrigin.current=null;setDirectKey(null);quiz.clear(); rememberExamTab(false); setExamNavigation(null); setHomeExitRequested(false); setTab('Тести'); setView('formats'); }
  function examExited() {
    const destination = examNavigation; setExamNavigation(null);
    if (destination === 'home') goHome();
    else if (destination) { rememberExamTab(destination === 'Іспит');  setTab(destination); }
  }
  function requestHome() {
    if (tab === 'Іспит' && examGuard) { setExamNavigation('home'); return; }
    if (tab === 'Тести' && view === 'formats'&&!completed) return;
    if (quiz.session && !quiz.session.finished) { setHomeExitRequested(true); setTab('Тести'); setView('quiz'); }
    else goHome();
  }
  function dataReset(result:ClearResult){
    quiz.clear();refreshStatistics();
    if(result.scope==='all'){
      preferences.acceptServer(result.preferences);setSizes({});setFilters({});setSelectedTopic(null);setQuery('');setView('formats');setSource('topic');setIntent(null);setSearchIntent(null);setRandomFilter('all');setRandomSize(20);
      setSearchState({query:'',match:'words',sort:'relevance',filter:'all',page:1,size:20});setCollections({mistakes:{topicId:null,page:1},saved:{topicId:null,page:1}});setPendingCategories(null);
    }
    if(result.scope==='all'||result.scope.split('+').includes('exams')){
      try{for(const key of Object.keys(localStorage))if(key.startsWith('pdr:exam:'))localStorage.removeItem(key);}catch{/* PostgreSQL remains authoritative. */}
      rememberExamTab(false);
    }
  }
  function openRule(section:number,locator:string,origin:'quiz'|'exam'|'review'){
    setTheoryReturn(origin);history.pushState({},'',ruleLink(section,locator));setTab('Теорія');
  }
  function returnFromRule(){
    const hash=theoryReturn==='review'&&completed?completedHash(completed):
      quiz.session?.launch?.source==='adaptive'?reviewHash(reviewLocation):location.pathname+location.search;
    history.replaceState({},'',hash);setTab(theoryReturn==='exam'?'Іспит':'Тести');
    if(theoryReturn==='quiz')setView('quiz');setTheoryReturn(null);
  }
  function openCompleted(route:CompletedLocation){
    history.pushState({},'',completedHash(route));setCompleted(route);setTab('Тести');
  }
  function inspectRun(id:string){
    completedOrigin.current={id,hash:location.hash,tab,isResult:tab==='Іспит'||view==='results'&&quiz.session?.runId===id};
    openCompleted({id,review:true});
  }
  function backToCompletedOrigin(){
    const origin=completedOrigin.current;
    if(!origin)return;
    completedOrigin.current=null;
    history.pushState({},'',origin.hash||location.pathname+location.search);
    setCompleted(null);setTab(origin.tab);
  }
  function showQuizResults(){
    setHomeExitRequested(false);
    if(!quiz.session?.launch?.reviewDemo)refreshStatistics();
    const lesson=quiz.session?.launch?.reviewLessonId;
    if(lesson){
      quiz.clear();openReview({lesson,block:null,demo:false,stage:'rule'});
      return;
    }
    if(quiz.session?.launch?.source==='adaptive'&&!quiz.session.launch.reviewDemo){
      const result:ReviewLocation={...reviewLocation,stage:'result'};
      history.replaceState({},'',reviewHash(result));setReviewLocation(result);
    }
    setView('results');
  }
  const title = tab === 'Тести' ? ({ formats: 'ТЕСТИ', 'category-required': 'КАТЕГОРІЇ', topics: 'ТЕМИ', settings: 'НАЛАШТУВАННЯ ПИТАНЬ', 'random-settings': 'ВИПАДКОВІ ПИТАННЯ', quiz: 'ТЕСТУВАННЯ', results: 'РЕЗУЛЬТАТИ', mistakes: 'МОЇ ПОМИЛКИ', saved: 'ЗАКЛАДКИ', difficult: '100 НАЙПОШИРЕНІШИХ ПОМИЛОК',author:'100 НАЙПОШИРЕНІШИХ ПОМИЛОК',search:'ПОШУК ЗАПИТАНЬ',adaptive:'ПОВТОРЕННЯ' }[view]) : undefined;
  const globalRanking=['difficult','author'].includes(view)||(['quiz','results'].includes(view)&&['difficult','author'].includes(source));
  let screen;
  if (tab === 'Адмінпанель') screen = <AccountAdmin route={adminRoute} onBack={openAccount}/>;
  else if (tab === 'Сповіщення') screen = <NotificationHistory notices={notifications} admin={!!account?.admin}/>;
  else if (tab === 'Параметри') screen = <SettingsPage key={accountEntry} preferences={preferences} initialAccountLogin={accountEntry>0&&!authenticated} initialProgress={accountEntry>0&&authenticated} account={account} onAccountChange={setAccount} progressStats={progressStats} onAdmin={()=>changeTab('Адмінпанель')} onCategories={changeCategories} activeTraining={!!quiz.session&&!quiz.session.finished} statisticsRevision={statisticsRevision} onReset={async()=>{if(!await preferences.reset())return false;quiz.clear();setSizes({});setFilters({});setSelectedTopic(null);setView('formats');refreshStatistics();return true;}} onDataReset={dataReset} onSessionsFinished={()=>{quiz.clear();refreshStatistics();}}/>;
  else if (tab === 'Іспит') screen = <ExamPage initialCategories={preferences.categories} exitRequested={examNavigation !== null} onGuardChange={setExamGuard} onContinue={() => setExamNavigation(null)} onExited={examExited} onStatisticsChange={refreshStatistics} onOpenRule={(section,locator)=>openRule(section,locator,'exam')} reportIssues={authenticated} onProgress={setExamProgress} onReview={inspectRun}/>;
  else if (tab === 'Теорія') screen = <>{theoryReturn&&<button className="back-link" onClick={returnFromRule}>Повернутися до {theoryReturn==='exam'?'результатів іспиту':theoryReturn==='review'?'розбору':'тесту'}</button>}<TheoryPage trackStudy={authenticated} /></>;
  else if(completed)screen=<CompletedPractice route={completed} onRoute={openCompleted} onHome={goHome}
    onOpenRule={(section,locator)=>openRule(section,locator,'review')}
    onBackToOriginal={completed.id===completedOrigin.current?.id?backToCompletedOrigin:undefined}
    originalIsResult={completedOrigin.current?.isResult}/>;
  else if(resumeId&&account?.id)screen=<Loading text="Відновлюємо тест із сервера…"/>;
  else if (view === 'formats') screen = <><ProOfferSpot placement="tests_home"/><TestFormats topics={topics} onTopics={openTopics} onCollection={openCollection} onRandom={openRandom} onSearch={openSearch} onAdaptive={learningAccess?()=>openReview():undefined} onResume={latestPractice?()=>setResumeId(latestPractice):undefined}/>{topicError && <Notice retry={() => setRetry(n => n + 1)}>{topicError}</Notice>}{quiz.error&&<Notice>{quiz.error}</Notice>}</>;
  else if (view==='adaptive') screen=!(reviewLocation.demo||reviewLocation.block)&&proLocked?
    <section><button className="back-link" onClick={goHome}>← До тестів</button><h1>Повторення</h1><SchoolAccessNotice feature="ai_review" source="review_link"/></section>:
    authenticated&&learningAccess&&(!(reviewLocation.demo||reviewLocation.block)||account?.admin)?
    <PersonalReview route={reviewLocation} categories={preferences.categories} onRoute={openReview}
      onBack={()=>{if(reviewLocation.lesson)openReview();
        else if(reviewLocation.block)openReview({...reviewLocation,block:null,stage:'rule'});
        else if(reviewLocation.demo)openReview();else goHome();}}
      onStart={(block,demo)=>void startAdaptive(block,demo)} onBegin={section=>void beginReviewLesson(section)} onInspect={inspectRun}
      starting={quiz.starting||openingLesson} error={lessonError||quiz.error}
      onCategories={chooseCategories} onTests={goHome} onTheory={()=>changeTab('Теорія')}/>:
    <section><h1>Повторення</h1><p>Ця сторінка доступна адміністраторам.</p><button className="button secondary" onClick={goHome}>До тестів</button></section>;
  else if(view==='search')screen=<QuestionSearch admin={!!account?.admin} categories={preferences.categories} state={searchState} onChange={patch=>{if(patch.query!==undefined&&questionFromHash()!==null){history.replaceState({},'',location.pathname+location.search);setDirectKey(null);}setSearchState(s=>({...s,...patch}));}} onBack={()=>{quiz.cancelStart();setView('formats');}} onChooseCategories={()=>{setRequestedScreen('search');chooseCategories();}} onStart={startSearch} starting={quiz.starting||preferences.loading} error={quiz.error} revision={statisticsRevision}/>;
  else if (view === 'category-required'&&preferences.loading) screen=<Loading text="Завантажуємо вибрані категорії…"/>;
  else if (view === 'category-required' || !preferences.categories.length&&!globalRanking&&!quiz.session) screen = <CategoryRequired onChoose={chooseCategories} onBack={() => setView('formats')} />;
  else if (view === 'topics') screen = <TopicPicker topics={topics} query={query} onQuery={setQuery} loading={loading} error={topicError} onRetry={() => setRetry(n => n + 1)} onSelect={chosen => { setSource('topic'); setIntent(null); setSelectedTopic(chosen); setView('settings'); }} onBack={() => setView('formats')} />;
  else if (view === 'settings' && topic) screen = <TestSettings topic={topic} size={size} filter={filter} onFilter={value => setFilters(previous => ({ ...previous, [topic.id]: value }))} onSize={value => setSizes(previous => ({ ...previous, [topic.id]: value }))} starting={quiz.starting} error={quiz.error} onStart={start} onBack={() => { quiz.cancelStart(); setView('topics'); }} />;
  else if (view === 'random-settings') screen = <RandomSettings loading={loading} loadError={topicError} onRetry={() => setRetry(n => n + 1)} topic={randomTopic} size={randomSize} filter={randomFilter} onFilter={setRandomFilter} onSize={setRandomSize} starting={quiz.starting} error={quiz.error} onStart={start} onBack={() => { quiz.cancelStart(); setView('formats'); }} />;
  else if (view === 'mistakes' || view === 'saved') screen = <QuestionCollection kind={view} categories={preferences.categories} topics={topics} topicId={collections[view].topicId} page={collections[view].page} onPage={collectionPage} onTopic={id => setCollections(previous => ({ ...previous, [view]: { topicId: id, page: 1 } }))} onBack={() => { quiz.cancelStart(); setView('formats'); }} onStart={startCollection} starting={quiz.starting} startError={quiz.error} />;
  else if (view === 'difficult' || view === 'author') screen = <DifficultQuestions key={view} collection={view==='author'?'author':'main'} onCollectionChange={collection=>{quiz.cancelStart();setRequestedScreen(collection==='main'?'difficult':'author');setView(collection==='main'?'difficult':'author');}} onBack={() => { quiz.cancelStart(); setView('formats'); }} onStart={startCollection} starting={quiz.starting} startError={quiz.error} />;
  else if (view === 'results' && quiz.session) screen = <Results session={quiz.session} starting={quiz.starting || source === 'random' && loading} error={quiz.error || (source === 'random' ? topicError : '')} onRestart={()=>void repeatSession()} onTopics={returnToLaunch} onBack={backToSettings} onReview={quiz.session.launch?.reviewDemo?undefined:()=>inspectRun(quiz.session!.runId)} />;
  else if (view === 'quiz' && quiz.session) screen = <Quiz session={quiz.session} pending={quiz.pending} error={quiz.error} onAnswer={async ordinal => { const result=await quiz.answer(ordinal);if(!quiz.session?.launch?.reviewDemo)refreshStatistics();return result; }} onGo={quiz.go} onFinish={quiz.finish} onSaveReview={quiz.saveReview} homeExitRequested={homeExitRequested} onContinue={() => setHomeExitRequested(false)} onResults={showQuizResults} onLeave={() => { if(!quiz.session?.launch?.reviewDemo)refreshStatistics(); if (homeExitRequested) goHome(); else if(source==='search'){if(questionFromHash()!==null)history.replaceState({},'',location.pathname+location.search);quiz.clear();setView('search');}else returnToLaunch(); }} onBookmark={async () => { await quiz.bookmark(); refreshStatistics(); }} bookmarkPending={quiz.bookmarkPending} autoAdvance={preferences.value.auto_advance} soundEnabled={preferences.value.sound_enabled} questionLoading={quiz.questionLoading} onRetryQuestion={quiz.retryQuestion} onOpenRule={(section,locator)=>openRule(section,locator,'quiz')} />;
  const activeRun=tab==='Тести'&&view==='quiz'&&!completed?quiz.session:null;
  const lessonProgress=activeRun?.launch?.reviewProgress;
  const testProgress=tab==='Іспит'?examProgress:activeRun?{
    answered:(lessonProgress?.before??0)+activeRun.questions.filter(question=>!!activeRun.answers[question.id]).length,
    total:lessonProgress?.total??activeRun.questions.length,
  }:undefined;
  return <ProInterest key={account?.id} enabled={proLocked} advertise={!account?.pilot_alias}><LearningCapture owner={authenticated&&!account?.pilot_alias?account?.id:undefined}><Layout title={tab==='Параметри'?'Кабінет':title} tab={tab} onTab={changeTab} onHome={requestHome} onAccount={openAccount} authenticated={authenticated} login={account?.login} firstName={account?.first_name} lastName={account?.last_name} progress={progress} testProgress={testProgress} notifications={notifications}>
    {account?.pilot_alias&&((tab==='Тести'&&view==='formats')||tab==='Параметри'&&location.hash==='#parameters')&&<StudyEntry href="#pilot"/>}
    {screen}
    <ConfirmDialog open={pendingCategories !== null} title="Змінити категорії?" confirm="Змінити категорії" onConfirm={()=>{void(async()=>{
      if(!pendingCategories)return;
      const saved=await (quiz.session?.launch?.source==='adaptive'?quiz.saveReview():quiz.finish());
      if(saved)await applyCategories(pendingCategories);
    })();}} onClose={() => setPendingCategories(null)}>
      <p>{quiz.session?.launch?.reviewPlanId?'Поточне повторення буде збережено у вихідних категоріях.':
        'Поточне тренування буде завершено зі збереженням відповідей.'} Новий тест використовуватиме вибрані категорії.</p>
      {quiz.error&&<Notice>{quiz.error}</Notice>}
    </ConfirmDialog>
  </Layout></LearningCapture></ProInterest>;
}
