// Synthetic UI sessions only. No practice answers are sent to an API.
import { StrictMode, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { Quiz } from '../src/components/Quiz';
import { ExamPage } from '../src/components/ExamPage';
import { Layout } from '../src/components/Layout';
import type { AnswerResult, PracticeSource, Session } from '../src/types';
import '../src/styles.css';
import '../src/redesign.css';
import '../src/categories.css';
import '../src/screens.css';
import '../src/learning.css';
import '../src/carousel.css';
import '../src/header.css';
import '../src/exam.css';
import '../src/theory.css';
import '../src/search-settings.css';
import '../src/appearance.css';

const params = new URLSearchParams(location.search);
const mode = params.get('mode') || 'topic';
function Practice() {
  const [session, setSession] = useState<Session>(() => ({
    launch: { source: mode as PracticeSource, scrollY: 0 },
    topic: { id: 0, code: mode === 'topic' ? 'fixture' : '', title: 'Перевірка навігації', question_count: 100 },
    questions: Array.from({ length: 100 }, (_, i) => ({ id: i + 1, topic_id: 0, source_key: `fixture:${i + 1}`, body: `Навігаційна перевірка ${i + 1}`, options: [{ ordinal: 1, body: 'Тестовий варіант' }, { ordinal: 2, body: 'Інший варіант' }], images: [] })),
    index: 0, answers: {}, size: 'all', startedAt: Date.now(), categories: ['B'], filter: 'all', runId: 'carousel-preview', finished: false,
    runType: mode === 'random' ? 'random' : mode === 'search' ? 'search' : 'standard',
  }));
  return <Quiz session={session} pending={null} error="" onAnswer={async ordinal => {
    const q = session.questions[session.index];
    const answer: AnswerResult = { question_id: q.id, selected_ordinal: ordinal, is_correct: ordinal === 1, correct_ordinal: 1, correct_answer: q.options[0], history_saved: false };
    setSession(s => ({ ...s, answers: { ...s.answers, [q.id]: answer } }));
    return answer;
  }} onGo={index => setSession(s => ({ ...s, index }))} onFinish={async () => true} onResults={() => {}} onLeave={() => {}} onBookmark={() => {}} bookmarkPending={false} autoAdvance={params.get('auto') === '1'} />;
}
createRoot(document.getElementById('root')!).render(<StrictMode><Layout tab={mode === 'exam' ? 'Іспит' : 'Тести'} onTab={() => {}} onHome={() => {}}>
  {mode === 'exam' ? <ExamPage initialCategories={['B']} exitRequested={false} onGuardChange={() => {}} onContinue={() => {}} onExited={() => {}} /> : <Practice />}
</Layout></StrictMode>);
