import type { Topic } from '../types';

export function TopicStatistics({ topic, compact = false }: { topic: Topic; compact?: boolean }) {
  if (topic.correct_unique === undefined) return <p className="history-unavailable">Статистика завантажується із сервера…</p>;
  const percent=topic.progress_percent??0;
  const mistakes=topic.current_mistakes??0;
  return <div className={`topic-statistics${compact ? ' compact' : ''}`}>
    <div className="topic-progress-label"><span>Правильно розв’язано {topic.correct_unique} із {topic.question_count}</span><strong>{percent}%</strong></div>
    <div className="topic-progress-track" role="progressbar" aria-label={`Правильно розв’язано запитань теми ${topic.code}`}
      aria-valuemin={0} aria-valuemax={topic.question_count} aria-valuenow={topic.correct_unique}><span style={{width:`${percent}%`}}/></div>
    <p>Правильних спроб: {topic.correct_answers ?? 0} · Помилкових спроб: {topic.incorrect_answers ?? 0}
      {mistakes>0&&<> <span className="topic-review-count">· На повторенні: {mistakes}</span></>}
    </p>
  </div>;
}
