import type { Topic } from '../types';

export function TopicStatistics({ topic, compact = false }: { topic: Topic; compact?: boolean }) {
  if (topic.answered_unique === undefined) return <p className="history-unavailable">Статистика завантажується із сервера…</p>;
  return <div className={`topic-statistics${compact ? ' compact' : ''}`}><div className="topic-progress-label"><span>Пройдено {topic.answered_unique} із {topic.question_count}</span><strong>{topic.progress_percent ?? 0}%</strong></div><div className="topic-progress-track" role="progressbar" aria-label={`Пройдено унікальних запитань теми ${topic.code}`} aria-valuemin={0} aria-valuemax={topic.question_count} aria-valuenow={topic.answered_unique}><span style={{ width: `${topic.progress_percent ?? 0}%` }} /></div><p>Правильних спроб: {topic.correct_answers ?? 0} · Помилкових спроб: {topic.incorrect_answers ?? 0}</p></div>;
}
