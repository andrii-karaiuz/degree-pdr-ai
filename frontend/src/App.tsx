import { useCallback, useEffect, useState } from 'react';
import { fetchPersonalTopics } from './api';
import { Layout } from './components/Layout';
import type { Tab } from './components/Layout';
import { TestFormats } from './components/TestFormats';
import { TopicPicker } from './components/TopicPicker';
import { TestSettings } from './components/TestSettings';
import { CategoryRequired } from './components/CategoryRequired';
import { QuestionCollection } from './components/QuestionCollection';
import { Quiz } from './components/Quiz';
import { Results } from './components/Results';
import { Placeholder } from './components/Placeholder';
import { ConfirmDialog, Notice } from './components/Shared';
import { CategorySettings } from './components/CategorySettings';
import { useCategories } from './hooks/useCategories';
import { useQuiz } from './hooks/useQuiz';
import type { CategoryCode, QuestionFilter, TestSize, Topic } from './types';
import { SplashScreen, useSplashScreen } from './components/SplashScreen';

type Screen = 'formats' | 'category-required' | 'topics' | 'settings' | 'quiz' | 'results' | 'mistakes' | 'saved';

export default function App() {
  const splashVisible = useSplashScreen();
  const preferences = useCategories();
  const [pendingCategories, setPendingCategories] = useState<CategoryCode[] | null>(null);
  const [tab, setTab] = useState<Tab>('Тести');
  const [view, setView] = useState<Screen>('formats');
  const [categoryEntry, setCategoryEntry] = useState<'parameters' | 'training'>('parameters');
  const [selectedTopic, setSelectedTopic] = useState<Topic | null>(null);
  const [sizes, setSizes] = useState<Record<number, TestSize>>({});
  const [filters, setFilters] = useState<Record<number, QuestionFilter>>({});
  const [source, setSource] = useState<'topic' | 'mistakes' | 'saved'>('topic');
  const [intent, setIntent] = useState<{ topic: Topic; ids?: number[] } | null>(null);
  const [requestedScreen, setRequestedScreen] = useState<'topics' | 'mistakes' | 'saved'>('topics');
  const [collections, setCollections] = useState({ mistakes: { topicId: null as number | null, page: 1 }, saved: { topicId: null as number | null, page: 1 } });
  const [query, setQuery] = useState('');
  const [topics, setTopics] = useState<Topic[]>([]);
  const [loading, setLoading] = useState(true);
  const [topicError, setTopicError] = useState('');
  const [retry, setRetry] = useState(0);
  const [statisticsRevision, setStatisticsRevision] = useState(0);
  const quiz = useQuiz();
  const topic = topics.find(t => t.id === selectedTopic?.id) || selectedTopic;
  const filter = topic ? filters[topic.id] ?? 'all' : 'all';
  const size = topic ? sizes[topic.id] ?? ((topic.filter_counts?.[filter] ?? topic.question_count) < 20 ? 'all' : 20) : 20;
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
    if (!preferences.categories.length) { setView('category-required'); return; }
    if (source !== 'topic' && intent) { await startCollection(intent.topic, intent.ids, source); return; }
    if (topic && await quiz.start(topic, size, preferences.categories, filter)) setView('quiz');
  }
  function openTopics() { setRequestedScreen('topics'); setSource('topic'); setView(preferences.categories.length ? 'topics' : 'category-required'); }
  function openCollection(kind: 'mistakes' | 'saved') { quiz.clear(); setRequestedScreen(kind); setSource(kind); setView(preferences.categories.length ? kind : 'category-required'); }
  async function startCollection(chosen: Topic, ids?: number[], origin?: 'mistakes' | 'saved') {
    const kind = origin || (view === 'saved' ? 'saved' : 'mistakes'); setSource(kind); setIntent({ topic: chosen, ids }); setSelectedTopic(chosen);
    if (await quiz.start(chosen, 'all', preferences.categories, kind, ids)) setView('quiz');
  }
  const collectionPage = useCallback((page: number) => { if (view === 'mistakes' || view === 'saved') setCollections(previous => ({ ...previous, [view]: { ...previous[view], page } })); }, [view]);
  function applyCategories(codes: CategoryCode[]) {
    const changed = codes.join(',') !== preferences.categories.join(',');
    if (changed) {
      quiz.clear(); setSelectedTopic(null); setQuery(''); setCollections({ mistakes: { topicId: null, page: 1 }, saved: { topicId: null, page: 1 } }); setView(codes.length ? (categoryEntry === 'training' ? requestedScreen : 'topics') : 'category-required');
    }
    preferences.save(codes); setPendingCategories(null);
    if (categoryEntry === 'training') { setTab('Тести'); if (changed || view === 'category-required') setView(codes.length ? requestedScreen : 'category-required'); }
  }
  function changeCategories(codes: CategoryCode[]) {
    if (codes.join(',') !== preferences.categories.join(',') && quiz.session && !quiz.session.finished) setPendingCategories(codes);
    else applyCategories(codes);
  }
  function chooseCategories() { if (quiz.starting) quiz.cancelStart(); setCategoryEntry('training'); setTab('Параметри'); }
  function changeTab(next: Tab) { if (quiz.starting) quiz.cancelStart(); setCategoryEntry('parameters'); setTab(next); }
  function backToSettings() { quiz.clear(); setStatisticsRevision(n => n + 1); setView(source === 'topic' ? 'settings' : source); }
  function toTopics() { quiz.clear(); openTopics(); }
  const title = tab === 'Тести' ? ({ formats: 'ТЕСТИ', 'category-required': 'КАТЕГОРІЇ', topics: 'ТЕМИ', settings: 'НАЛАШТУВАННЯ ПИТАНЬ', quiz: 'ТЕСТУВАННЯ', results: 'РЕЗУЛЬТАТИ', mistakes: 'МОЇ ПОМИЛКИ', saved: 'ЗБЕРЕЖЕНІ ПИТАННЯ' }[view]) : undefined;
  let screen;
  if (tab === 'Параметри') screen = <CategorySettings key={categoryEntry} initialEditing={categoryEntry === 'training'} onBack={categoryEntry === 'training' ? () => { setTab('Тести'); setView(preferences.categories.length ? view : 'category-required'); } : undefined} selected={preferences.categories} onSave={changeCategories} storageWarning={preferences.storageWarning} />;
  else if (tab !== 'Тести') screen = <Placeholder tab={tab} onTests={() => setTab('Тести')} />;
  else if (view === 'formats') screen = <><TestFormats topics={topics} onTopics={openTopics} onCollection={openCollection} />{topicError && <Notice retry={() => setRetry(n => n + 1)}>{topicError}</Notice>}</>;
  else if (view === 'category-required' || !preferences.categories.length) screen = <CategoryRequired onChoose={chooseCategories} onBack={() => setView('formats')} />;
  else if (view === 'topics') screen = <TopicPicker topics={topics} query={query} onQuery={setQuery} loading={loading} error={topicError} onRetry={() => setRetry(n => n + 1)} onSelect={chosen => { setSource('topic'); setIntent(null); setSelectedTopic(chosen); setView('settings'); }} onBack={() => setView('formats')} />;
  else if (view === 'settings' && topic) screen = <TestSettings topic={topic} size={size} filter={filter} onFilter={value => setFilters(previous => ({ ...previous, [topic.id]: value }))} onSize={value => setSizes(previous => ({ ...previous, [topic.id]: value }))} starting={quiz.starting} error={quiz.error} onStart={start} onBack={() => { quiz.cancelStart(); setView('topics'); }} />;
  else if (view === 'mistakes' || view === 'saved') screen = <QuestionCollection kind={view} categories={preferences.categories} topics={topics} topicId={collections[view].topicId} page={collections[view].page} onPage={collectionPage} onTopic={id => setCollections(previous => ({ ...previous, [view]: { topicId: id, page: 1 } }))} onBack={() => { quiz.cancelStart(); setView('formats'); }} onStart={startCollection} starting={quiz.starting} startError={quiz.error} />;
  else if (view === 'results' && quiz.session) screen = <Results session={quiz.session} starting={quiz.starting} error={quiz.error} onRestart={start} onTopics={toTopics} onBack={backToSettings} />;
  else if (view === 'quiz' && quiz.session) screen = <Quiz session={quiz.session} pending={quiz.pending} error={quiz.error} onAnswer={async ordinal => { await quiz.answer(ordinal); setStatisticsRevision(n => n + 1); }} onGo={quiz.go} onFinish={quiz.finish} onResults={() => { setStatisticsRevision(n => n + 1); setView('results'); }} onLeave={() => { setStatisticsRevision(n => n + 1); toTopics(); }} onBookmark={async () => { await quiz.bookmark(); setStatisticsRevision(n => n + 1); }} bookmarkPending={quiz.bookmarkPending} />;
  return <><Layout title={title} inert={splashVisible} tab={tab} onTab={changeTab}>
    {tab === 'Тести' && <div className="category-filter-note"><span>{preferences.categories.length ? `Категорії: ${preferences.categories.join(', ')}` : 'Оберіть категорію для початку тренування'}</span><button className="text-button" onClick={chooseCategories}>Змінити категорії</button></div>}
    {screen}
    <ConfirmDialog open={pendingCategories !== null} title="Змінити категорії?" confirm="Змінити категорії" onConfirm={() => pendingCategories && applyCategories(pendingCategories)} onClose={() => setPendingCategories(null)}><p>Поточне тренування буде скинуто. Новий тест використовуватиме вибрані категорії.</p></ConfirmDialog>
  </Layout>{splashVisible && <SplashScreen />}</>;
}
