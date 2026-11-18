import { useCallback, useEffect, useRef, useState } from 'react';
import { fetchPersonalTopics,searchQuestions } from './api';
import { Layout } from './components/Layout';
import type { Tab } from './components/Layout';
import { TestFormats } from './components/TestFormats';
import { TopicPicker } from './components/TopicPicker';
import { TestSettings } from './components/TestSettings';
import { RandomSettings } from './components/RandomSettings';
import { CategoryRequired } from './components/CategoryRequired';
import { QuestionCollection } from './components/QuestionCollection';
import { DifficultQuestions } from './components/DifficultQuestions';
import { ExamPage } from './components/ExamPage';
import { Quiz } from './components/Quiz';
import { Results } from './components/Results';
import { TheoryPage } from './components/TheoryPage';
import { ConfirmDialog, Loading, Notice } from './components/Shared';
import { SettingsPage } from './components/SettingsPage';
import { QuestionSearch } from './components/QuestionSearch';
import { questionFromHash } from './questionLinks';
import type { SearchState } from './components/QuestionSearch';
import { usePreferences } from './hooks/usePreferences';
import { useQuiz } from './hooks/useQuiz';
import type { CategoryCode, PracticeLaunch, PracticeSource, QuestionFilter, SearchSpec, TestSize, Topic } from './types';
import { CATEGORY_CODES } from './types';
import { SplashScreen, useSplashScreen } from './components/SplashScreen';
import { randomPool } from './random';
import { examWasOpen, rememberExamTab } from './hooks/useExam';
import type { ClearResult } from './preferences';
import {ruleLink} from './theory';

type Screen = 'formats' | 'category-required' | 'topics' | 'settings' | 'random-settings' | 'quiz' | 'results' | 'mistakes' | 'saved' | 'difficult' | 'author' | 'search';

export default function App() {
  const splashVisible = useSplashScreen();
  const preferences = usePreferences({readOnly:questionFromHash()!==null});
  const [pendingCategories, setPendingCategories] = useState<CategoryCode[] | null>(null);
  const [tab, setTab] = useState<Tab>(() => questionFromHash()!==null?'Тести':examWasOpen() ? 'Іспит' : location.hash.startsWith('#theory') ? 'Теорія' : 'Тести');
  const [examGuard, setExamGuard] = useState(false);
  const [examNavigation, setExamNavigation] = useState<Tab | 'home' | null>(null);
  const [theoryReturn,setTheoryReturn]=useState<'quiz'|'exam'|null>(null);
  const [directKey,setDirectKey]=useState<string|null>(()=>questionFromHash());
  const [view, setView] = useState<Screen>(()=>questionFromHash()!==null?'search':'formats');
  const [categoryEntry, setCategoryEntry] = useState<'parameters' | 'training'>('parameters');
  const [selectedTopic, setSelectedTopic] = useState<Topic | null>(null);
  const [sizes, setSizes] = useState<Record<number, TestSize>>({});
  const [filters, setFilters] = useState<Record<number, QuestionFilter>>({});
  const [source, setSource] = useState<'topic' | 'mistakes' | 'saved' | 'random' | 'difficult' | 'author' | 'search'>('topic');
  const [searchState,setSearchState]=useState<SearchState>({query:questionFromHash()||'',match:'words',sort:'relevance',filter:'all',page:1,size:20});
  const [searchIntent,setSearchIntent]=useState<{spec:SearchSpec;filter:QuestionFilter;size:TestSize;total:number}|null>(null);
  const [randomSize, setRandomSize] = useState<TestSize>(20);
  const [randomFilter, setRandomFilter] = useState<QuestionFilter>('all');
  const [intent, setIntent] = useState<{ topic: Topic; ids?: number[] } | null>(null);
  const [requestedScreen, setRequestedScreen] = useState<'topics' | 'mistakes' | 'saved' | 'random-settings' | 'difficult' | 'author' | 'search'>('topics');
  const [collections, setCollections] = useState({ mistakes: { topicId: null as number | null, page: 1 }, saved: { topicId: null as number | null, page: 1 } });
  const [query, setQuery] = useState('');
  const [topics, setTopics] = useState<Topic[]>([]);
  const [loading, setLoading] = useState(true);
  const [topicError, setTopicError] = useState('');
  const [retry, setRetry] = useState(0);
  const [statisticsRevision, setStatisticsRevision] = useState(0);
  const refreshStatistics = useCallback(() => setStatisticsRevision(n => n + 1), []);
  const [homeExitRequested, setHomeExitRequested] = useState(false);
  const quiz = useQuiz();
  const restoreList=useRef<{screen:Screen;y:number}|null>(null);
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
    const destination:Screen=context?context.source==='topic'?'topics':context.source==='random'?'random-settings':context.source:'formats';
    if(questionFromHash()!==null)history.replaceState({},'',location.pathname+location.search);
    setDirectKey(null);if(context)setSource(context.source);restoreList.current={screen:destination,y:context?.scrollY??0};quiz.clear();setView(destination);refreshStatistics();
  }
  async function repeatSession(){
    const session=quiz.session;if(!session)return;
    // Replay the exact IDs, even if an answered question has left "mistakes"
    // or the live ranking changed. The original list context stays unchanged.
    if(await quiz.start({...session.topic,question_count:session.questions.length,filter_counts:undefined},'all',session.categories,'all',session.questions.map(q=>q.id),session.runType,session.runType==='search'?searchIntent?.spec:undefined,session.launch))setView('quiz');
  }
  const topic = topics.find(t => t.id === selectedTopic?.id) || selectedTopic;
  const filter = topic ? filters[topic.id] ?? 'all' : 'all';
  const defaultSize:TestSize=preferences.value.question_count==='all'?'all':Number(preferences.value.question_count);
  const size = topic ? sizes[topic.id] ?? (defaultSize==='all'||(topic.filter_counts?.[filter] ?? topic.question_count)<Number(defaultSize)?'all':defaultSize) : defaultSize;
  const randomTopic = randomPool(topics);
  useEffect(()=>{
    // A fast click must wait for server-owned preferences. An empty device
    // cache does not mean that this profile has no selected categories.
    if(tab==='Тести'&&view==='category-required'&&!preferences.loading&&preferences.categories.length)setView(requestedScreen);
  },[tab,view,preferences.loading,preferences.categories,requestedScreen]);
  useEffect(()=>{const next:TestSize=preferences.value.question_count==='all'?'all':Number(preferences.value.question_count);setSizes({});setRandomSize(next);setSearchState(s=>({...s,size:next}));},[preferences.value.question_count]);
  useEffect(() => {
    function theoryLink() {
      const question=questionFromHash();
      // Quiz owns its temporary Back-guard history entries. The same question
      // URL must not restart the run or replace the user's original search.
      if(source==='search'&&quiz.session&&(view==='quiz'||view==='results')&&question===quiz.session.questions[quiz.session.index]?.source_key)return;
      if(question!==null){if(tab==='Іспит'&&examGuard)return;setDirectKey(question);setSearchState(state=>({...state,query:question,page:1}));setSource('search');setView('search');setTab('Тести');}
      else if(location.hash.startsWith('#theory')){if(tab==='Іспит'&&examGuard)setExamNavigation('Теорія');else setTab('Теорія');}
      else {if(tab==='Теорія')setTab('Тести');setDirectKey(null);}
    }
    window.addEventListener('hashchange', theoryLink); window.addEventListener('popstate', theoryLink);
    return () => { window.removeEventListener('hashchange', theoryLink); window.removeEventListener('popstate', theoryLink); };
  }, [tab, examGuard,view,source]);
  useEffect(() => {
    const controller = new AbortController(); setLoading(true); setTopicError(''); setTopics([]);
    fetchPersonalTopics(controller.signal, preferences.categories).then(data => { if (!controller.signal.aborted) setTopics(data); }).catch(e => { if (!controller.signal.aborted) setTopicError(e instanceof Error ? e.message : 'Не вдалося завантажити теми.'); }).finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [retry, preferences.categories, statisticsRevision]);
  useEffect(() => {
    window.scrollTo({ top: 0, behavior: 'auto' });
    if (!splashVisible) { const heading = document.querySelector<HTMLElement>('#main-content h1'); heading?.setAttribute('tabindex', '-1'); heading?.focus({ preventScroll: true }); }
  }, [view, tab, topic?.id, splashVisible]);
  async function start() {
    if(preferences.loading)return;
    if (!preferences.categories.length) { setView('category-required'); return; }
    if (source === 'random') {
      if (topicError) { setView('random-settings'); return; }
      if (!loading && !topicError && await quiz.start(randomTopic, randomSize, preferences.categories, randomFilter, undefined, 'random',undefined,launchContext('random'))) setView('quiz');
      return;
    }
    if(source==='search'&&searchIntent){await startSearch(searchIntent.spec,searchIntent.filter,searchIntent.size,searchIntent.total);return;}
    if (source !== 'topic' && source!=='search' && intent) { await startCollection(intent.topic, intent.ids, source); return; }
    if (topic && await quiz.start(topic, size, preferences.categories, filter,undefined,'standard',undefined,launchContext('topic'))) setView('quiz');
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
  async function startCollection(chosen: Topic, ids?: number[], origin?: 'mistakes' | 'saved' | 'difficult' | 'author') {
    const kind = origin || (view === 'saved' ? 'saved' : view === 'difficult' ? 'difficult' : view === 'author' ? 'author' : 'mistakes'); setSource(kind); setIntent({ topic: chosen, ids }); setSelectedTopic(chosen);
    if (await quiz.start(chosen, 'all', kind==='difficult'||kind==='author'?[...CATEGORY_CODES]:preferences.categories, kind === 'difficult' || kind === 'author' ? 'all' : kind, ids,'standard',undefined,launchContext(kind))) setView('quiz');
  }
  const collectionPage = useCallback((page: number) => { if (view === 'mistakes' || view === 'saved') setCollections(previous => ({ ...previous, [view]: { ...previous[view], page } })); }, [view]);
  async function applyCategories(codes: CategoryCode[]) {
    const changed = codes.join(',') !== preferences.categories.join(',');
    if(!await preferences.save(codes))return false;
    if (changed) {
      quiz.clear(); setSelectedTopic(null); setQuery(''); setCollections({ mistakes: { topicId: null, page: 1 }, saved: { topicId: null, page: 1 } }); setView(codes.length ? (categoryEntry === 'training' ? requestedScreen : 'topics') : 'category-required');
    }
    setSearchState(s=>({...s,page:1}));setPendingCategories(null);
    if (categoryEntry === 'training') { setTab('Тести'); if (changed || view === 'category-required') setView(codes.length ? requestedScreen : 'category-required'); }
    return true;
  }
  async function changeCategories(codes: CategoryCode[]) {
    if (codes.join(',') !== preferences.categories.join(',') && quiz.session && !quiz.session.finished) {setPendingCategories(codes);return false;}
    return applyCategories(codes);
  }
  function chooseCategories() { if (quiz.starting) quiz.cancelStart(); setCategoryEntry('training'); setTab('Параметри'); }
  function changeTab(next: Tab) { if (tab === 'Іспит' && examGuard && next !== 'Іспит') { setExamNavigation(next); return; } if(next==='Теорія'&&!location.hash.startsWith('#theory'))history.pushState({},'','#theory');else if(next!=='Теорія'&&location.hash.startsWith('#theory'))history.replaceState({},'',location.pathname+location.search); if (quiz.starting) quiz.cancelStart(); rememberExamTab(next === 'Іспит'); setCategoryEntry('parameters'); setTab(next); }
  function backToSettings() { if(!quiz.session?.launch){returnToLaunch();return;} if(quiz.session?.launch&&!['topic','random'].includes(quiz.session.launch.source)){returnToLaunch();return;} if(source==='search'&&questionFromHash()!==null)history.replaceState({},'',location.pathname+location.search);quiz.clear(); setStatisticsRevision(n => n + 1); setView(source === 'random' ? 'random-settings' : source === 'topic' ? 'settings' : source); }
  function goHome() { if(location.hash.startsWith('#theory')||questionFromHash()!==null)history.replaceState({},'',location.pathname+location.search); setDirectKey(null);quiz.clear(); rememberExamTab(false); setExamNavigation(null); setHomeExitRequested(false); setCategoryEntry('parameters'); setTab('Тести'); setView('formats'); }
  function examExited() {
    const destination = examNavigation; setExamNavigation(null);
    if (destination === 'home') goHome();
    else if (destination) { rememberExamTab(destination === 'Іспит'); setCategoryEntry('parameters'); setTab(destination); }
  }
  function requestHome() {
    if (tab === 'Іспит' && examGuard) { setExamNavigation('home'); return; }
    if (tab === 'Тести' && view === 'formats') return;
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
  function openRule(section:number,locator:string,origin:'quiz'|'exam'){
    setTheoryReturn(origin);history.pushState({},'',ruleLink(section,locator));setTab('Теорія');
  }
  function returnFromRule(){
    history.replaceState({},'',location.pathname+location.search);setTab(theoryReturn==='exam'?'Іспит':'Тести');
    if(theoryReturn==='quiz')setView('quiz');setTheoryReturn(null);
  }
  const title = tab === 'Тести' ? ({ formats: 'ТЕСТИ', 'category-required': 'КАТЕГОРІЇ', topics: 'ТЕМИ', settings: 'НАЛАШТУВАННЯ ПИТАНЬ', 'random-settings': 'ВИПАДКОВІ ПИТАННЯ', quiz: 'ТЕСТУВАННЯ', results: 'РЕЗУЛЬТАТИ', mistakes: 'МОЇ ПОМИЛКИ', saved: 'ЗАКЛАДКИ', difficult: '100 НАЙПОШИРЕНІШИХ ПОМИЛОК',author:'100 НАЙПОШИРЕНІШИХ ПОМИЛОК',search:'ПОШУК ЗАПИТАНЬ' }[view]) : undefined;
  const globalRanking=['difficult','author'].includes(view)||(['quiz','results'].includes(view)&&['difficult','author'].includes(source));
  let screen;
  if (tab === 'Параметри') screen = <SettingsPage key={categoryEntry} preferences={preferences} initialCategories={categoryEntry==='training'} onCategories={changeCategories} onBack={categoryEntry==='training'?()=>{setTab('Тести');setView(preferences.categories.length||view==='search'?view:'category-required');}:undefined} activeTraining={!!quiz.session&&!quiz.session.finished} statisticsRevision={statisticsRevision} onReset={async()=>{if(!await preferences.reset())return false;quiz.clear();setSizes({});setFilters({});setSelectedTopic(null);setView('formats');refreshStatistics();return true;}} onDataReset={dataReset} onSessionsFinished={()=>{quiz.clear();refreshStatistics();}}/>;
  else if (tab === 'Іспит') screen = <ExamPage initialCategories={preferences.categories} exitRequested={examNavigation !== null} onGuardChange={setExamGuard} onContinue={() => setExamNavigation(null)} onExited={examExited} onStatisticsChange={refreshStatistics} onOpenRule={(section,locator)=>openRule(section,locator,'exam')} />;
  else if (tab === 'Теорія') screen = <>{theoryReturn&&<button className="back-link" onClick={returnFromRule}>Повернутися до {theoryReturn==='exam'?'результатів іспиту':'тесту'}</button>}<TheoryPage /></>;
  else if (view === 'formats') screen = <><TestFormats topics={topics} onTopics={openTopics} onCollection={openCollection} onRandom={openRandom} onSearch={openSearch} />{topicError && <Notice retry={() => setRetry(n => n + 1)}>{topicError}</Notice>}</>;
  else if(view==='search')screen=<QuestionSearch categories={preferences.categories} state={searchState} onChange={patch=>{if(patch.query!==undefined&&questionFromHash()!==null){history.replaceState({},'',location.pathname+location.search);setDirectKey(null);}setSearchState(s=>({...s,...patch}));}} onBack={()=>{quiz.cancelStart();setView('formats');}} onChooseCategories={()=>{setRequestedScreen('search');chooseCategories();}} onStart={startSearch} starting={quiz.starting||preferences.loading} error={quiz.error} revision={statisticsRevision}/>;
  else if (view === 'category-required'&&preferences.loading) screen=<Loading text="Завантажуємо вибрані категорії…"/>;
  else if (view === 'category-required' || !preferences.categories.length&&!globalRanking) screen = <CategoryRequired onChoose={chooseCategories} onBack={() => setView('formats')} />;
  else if (view === 'topics') screen = <TopicPicker topics={topics} query={query} onQuery={setQuery} loading={loading} error={topicError} onRetry={() => setRetry(n => n + 1)} onSelect={chosen => { setSource('topic'); setIntent(null); setSelectedTopic(chosen); setView('settings'); }} onBack={() => setView('formats')} />;
  else if (view === 'settings' && topic) screen = <TestSettings topic={topic} size={size} filter={filter} onFilter={value => setFilters(previous => ({ ...previous, [topic.id]: value }))} onSize={value => setSizes(previous => ({ ...previous, [topic.id]: value }))} starting={quiz.starting} error={quiz.error} onStart={start} onBack={() => { quiz.cancelStart(); setView('topics'); }} />;
  else if (view === 'random-settings') screen = <RandomSettings loading={loading} loadError={topicError} onRetry={() => setRetry(n => n + 1)} topic={randomTopic} size={randomSize} filter={randomFilter} onFilter={setRandomFilter} onSize={setRandomSize} starting={quiz.starting} error={quiz.error} onStart={start} onBack={() => { quiz.cancelStart(); setView('formats'); }} />;
  else if (view === 'mistakes' || view === 'saved') screen = <QuestionCollection kind={view} categories={preferences.categories} topics={topics} topicId={collections[view].topicId} page={collections[view].page} onPage={collectionPage} onTopic={id => setCollections(previous => ({ ...previous, [view]: { topicId: id, page: 1 } }))} onBack={() => { quiz.cancelStart(); setView('formats'); }} onStart={startCollection} starting={quiz.starting} startError={quiz.error} />;
  else if (view === 'difficult' || view === 'author') screen = <DifficultQuestions key={view} collection={view==='author'?'author':'main'} onCollectionChange={collection=>{quiz.cancelStart();setRequestedScreen(collection==='main'?'difficult':'author');setView(collection==='main'?'difficult':'author');}} onBack={() => { quiz.cancelStart(); setView('formats'); }} onStart={startCollection} starting={quiz.starting} startError={quiz.error} />;
  else if (view === 'results' && quiz.session) screen = <Results session={quiz.session} starting={quiz.starting || source === 'random' && loading} error={quiz.error || (source === 'random' ? topicError : '')} onRestart={()=>void repeatSession()} onTopics={returnToLaunch} onBack={backToSettings} />;
  else if (view === 'quiz' && quiz.session) screen = <Quiz session={quiz.session} pending={quiz.pending} error={quiz.error} onAnswer={async ordinal => { const result=await quiz.answer(ordinal); setStatisticsRevision(n => n + 1);return result; }} onGo={quiz.go} onFinish={quiz.finish} homeExitRequested={homeExitRequested} onContinue={() => setHomeExitRequested(false)} onResults={() => { setHomeExitRequested(false); setStatisticsRevision(n => n + 1); setView('results'); }} onLeave={() => { setStatisticsRevision(n => n + 1); if (homeExitRequested) goHome(); else if(source==='search'){if(questionFromHash()!==null)history.replaceState({},'',location.pathname+location.search);quiz.clear();setView('search');}else returnToLaunch(); }} onBookmark={async () => { await quiz.bookmark(); setStatisticsRevision(n => n + 1); }} bookmarkPending={quiz.bookmarkPending} autoAdvance={preferences.value.auto_advance} soundEnabled={preferences.value.sound_enabled} questionLoading={quiz.questionLoading} onRetryQuestion={quiz.retryQuestion} onOpenRule={(section,locator)=>openRule(section,locator,'quiz')} />;
  return <><Layout title={title} inert={splashVisible} tab={tab} onTab={changeTab} onHome={requestHome}>
    {tab === 'Тести'&&!globalRanking && <div className="category-filter-note"><span>{preferences.categories.length ? `Категорії: ${preferences.categories.join(', ')}` : 'Оберіть категорію для початку тренування'}</span><button className="text-button" onClick={chooseCategories}>Змінити категорії</button></div>}
    {screen}
    <ConfirmDialog open={pendingCategories !== null} title="Змінити категорії?" confirm="Змінити категорії" onConfirm={()=>{void(async()=>{if(pendingCategories&&await quiz.finish())await applyCategories(pendingCategories);})();}} onClose={() => setPendingCategories(null)}><p>Поточне тренування буде завершено зі збереженням відповідей. Новий тест використовуватиме вибрані категорії.</p>{quiz.error&&<Notice>{quiz.error}</Notice>}</ConfirmDialog>
  </Layout>{splashVisible && <SplashScreen />}</>;
}
