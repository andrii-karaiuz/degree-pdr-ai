import { ArrowLeft, ChevronRight, Search } from 'lucide-react';
import { useMemo } from 'react';
import type { Topic } from '../types';
import { Loading, Notice } from './Shared';
import { questionWord, topicWord } from '../labels';
import { TopicStatistics } from './TopicStatistics';

export function TopicPicker({ topics, loading, error, onRetry, onSelect, onBack, query, onQuery }: { topics: Topic[]; loading: boolean; error: string; onRetry: () => void; onSelect: (topic: Topic) => void; onBack: () => void; query: string; onQuery: (query: string) => void }) {
  const filtered = useMemo(() => topics.filter(t => `${t.code} ${t.title}`.toLocaleLowerCase('uk-UA').includes(query.trim().toLocaleLowerCase('uk-UA'))), [topics, query]);
  const total = topics.reduce((sum, t) => sum + t.question_count, 0);
  return <section className="topics-screen" data-screen="topics"><button className="back-link" onClick={onBack}><ArrowLeft size={16} /> Назад</button>
    <div className="eyebrow">ТЕСТИ ЗА ТЕМАМИ</div><h1>Теми</h1>
    <p className="lead">{loading ? 'Завантажуємо доступні теми…' : error ? 'Кількості будуть доступні після відновлення з’єднання.' : `${topics.length} ${topicWord(topics.length)} · ${total.toLocaleString('uk-UA')} ${questionWord(total)}. Оберіть тему, щоб перейти до налаштувань.`}</p>
    <label className="search-field"><Search size={19} /><input placeholder="Знайти тему за назвою або номером" aria-label="Знайти тему" value={query} onChange={e => onQuery(e.target.value)} /></label>
    <p className="history-unavailable">Прогрес — частка унікальних запитань, на які ви вже відповідали, незалежно від правильності.</p>
    <div className="list-caption"><span>{query ? 'Знайдені теми' : 'Доступні теми'}</span>{!loading && !error && <span>{filtered.length}</span>}</div>
    {loading ? <Loading text="Завантажуємо теми…" /> : error ? <Notice retry={onRetry}>{error}</Notice> : filtered.length ? <div className="topic-list" role="group" aria-label="Теми запитань">{filtered.map(t => <button className="topic-row" key={t.id} onClick={() => onSelect(t)}><span className="topic-code">{t.code}.</span><div className="topic-title">{t.title}<TopicStatistics topic={t} compact /></div><span className="topic-count">{t.question_count}<small>{questionWord(t.question_count)}</small></span><ChevronRight className="topic-row-indicator" size={19} aria-hidden="true" /></button>)}</div> : <div className="empty-state"><Search size={30} /><h2>Тему не знайдено</h2><p>Спробуйте іншу назву або номер.</p><button className="text-button" onClick={() => onQuery('')}>Показати всі теми</button></div>}
  </section>;
}
