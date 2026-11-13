import { ArrowLeft, BookmarkMinus, ChevronLeft, ChevronRight, Play } from 'lucide-react';
import { useEffect, useState } from 'react';
import { fetchPersonalQuestions, setBookmark } from '../api';
import type { CategoryCode, Question, QuestionPage, Topic } from '../types';
import { Loading, Notice } from './Shared';

export function QuestionCollection({ kind, categories, topics, topicId, page, onTopic, onPage, onBack, onStart, starting, startError }: { kind: 'mistakes' | 'saved'; categories: CategoryCode[]; topics: Topic[]; topicId: number | null; page: number; onTopic: (id: number | null) => void; onPage: (page: number) => void; onBack: () => void; onStart: (topic: Topic, questionIds?: number[]) => void; starting: boolean; startError: string }) {
  const [data, setData] = useState<QuestionPage | null>(null); const [loading, setLoading] = useState(true); const [error, setError] = useState(''); const [retry, setRetry] = useState(0); const [pending, setPending] = useState<number | null>(null);
  useEffect(() => {
    const controller = new AbortController(); setLoading(true); setError('');
    fetchPersonalQuestions(kind, categories, topicId, page, controller.signal).then(value => { if (!controller.signal.aborted) { if (page > Math.max(1, value.total_pages)) onPage(Math.max(1, value.total_pages)); else setData(value); } }).catch(e => { if (!controller.signal.aborted) setError(e instanceof Error ? e.message : 'Не вдалося завантажити запитання.'); }).finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [kind, categories, topicId, page, retry, onPage]);
  const title = kind === 'mistakes' ? 'Мої помилки' : 'Збережені питання';
  function collectionTopic(): Topic { return { id: topicId || 0, code: topicId ? topics.find(t => t.id === topicId)?.code || '' : '', title, question_count: data?.total || 0 }; }
  function single(question: Question) { const topic = topics.find(t => t.id === question.topic_id); if (topic) onStart({ ...topic, question_count: 1 }, [question.id]); }
  async function remove(question: Question) {
    setPending(question.id); setError('');
    try { await setBookmark(question.id, false, categories); setRetry(n => n + 1); } catch (e) { setError(e instanceof Error ? e.message : 'Не вдалося прибрати закладку.'); } finally { setPending(null); }
  }
  return <section className="question-collection" data-screen={kind}><button className="back-link" onClick={onBack}><ArrowLeft size={16} /> Назад</button><h1>{title}</h1><p className="lead">{kind === 'mistakes' ? 'Усі запитання, де хоча б раз була помилка. Подальша правильна відповідь не видаляє попередніх помилок.' : 'Ваші закладки з урахуванням обраних категорій.'}</p><label className="field-label" htmlFor="collection-topic">Фільтр за темою</label><select id="collection-topic" value={topicId || ''} onChange={e => onTopic(e.target.value ? Number(e.target.value) : null)}><option value="">Усі доступні теми</option>{topics.map(t => <option key={t.id} value={t.id}>{t.code}. {t.title}</option>)}</select>
    {error && <Notice retry={() => setRetry(n => n + 1)}>{error}</Notice>}{startError && <Notice>{startError}</Notice>}
    {loading ? <Loading /> : data && !error ? <><div className="collection-heading"><strong>Запитань: {data.total}</strong><button className="button primary" disabled={!data.total || starting} onClick={() => onStart(collectionTopic())}><Play size={17} />{starting ? 'Готуємо…' : 'Пройти всі'}</button></div>{data.items.length ? <div className="collection-list">{data.items.map(q => <article key={q.id}><button className="collection-question" onClick={() => single(q)} disabled={starting}><span className="question-source">{q.source_key}</span><strong>{q.body}</strong>{kind === 'mistakes' && <small>Помилкових спроб: {q.mistake_count ?? 0}</small>}<span className="text-button">Повторити запитання <ChevronRight size={16} /></span></button>{kind === 'saved' && <button className="bookmark-button" aria-label={`Прибрати зі збережених ${q.source_key}`} onClick={() => remove(q)} disabled={pending === q.id}><BookmarkMinus size={21} /></button>}</article>)}</div> : <div className="empty-state"><h2>{kind === 'mistakes' ? 'Помилок за цими фільтрами немає' : 'Збережених питань за цими фільтрами немає'}</h2><p>{kind === 'mistakes' ? 'Збережені помилки з’являться тут після відповідей у тесті.' : 'Натисніть закладку біля запитання під час тестування.'}</p></div>}{data.total_pages > 1 && <div className="collection-pagination"><button className="button secondary" disabled={page <= 1} onClick={() => onPage(page - 1)}><ChevronLeft size={17} /> Попередня</button><span>{page} / {data.total_pages}</span><button className="button secondary" disabled={page >= data.total_pages} onClick={() => onPage(page + 1)}>Наступна <ChevronRight size={17} /></button></div>}</> : null}
  </section>;
}
