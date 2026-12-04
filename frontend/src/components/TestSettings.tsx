import { ArrowLeft, Play } from 'lucide-react';
import type { QuestionFilter, TestSize, Topic } from '../types';
import { Notice } from './Shared';
import { TopicStatistics } from './TopicStatistics';

export function questionCount(size: TestSize, maximum: number) {
  return Math.min(maximum, Math.max(1, size === 'all' ? maximum : Math.floor(Number(size)) || 1));
}

export function availableQuestionCount(topic: Topic, filter: QuestionFilter) {
  return topic.filter_counts?.[filter] ?? (filter === 'all' ? topic.question_count : 0);
}

const presets = [10, 20, 'all'] as const;

export function TestSettings({ topic, size, starting, error, onSize, onStart, onBack, filter = 'all', onFilter, variant = 'topic' }: { topic: Topic; size: TestSize; starting: boolean; error: string; onSize: (size: TestSize) => void; onStart: () => void; onBack: () => void; filter?: QuestionFilter; onFilter?: (filter: QuestionFilter) => void; variant?: 'topic' | 'random' }) {
  const maximum = availableQuestionCount(topic, filter);
  const count = questionCount(size, maximum);
  const isTopic = variant === 'topic';
  const selected = size === 'all' || (isTopic && Number(size) > maximum) ? 'all' : Number(size);
  const choices = isTopic ? presets.filter(value => value === 'all' || value <= maximum) : presets;
  return <section className="test-settings-screen" data-screen={variant === 'random' ? 'random-settings' : 'settings'}>
    <button className="back-link" onClick={onBack}><ArrowLeft size={16} /> Назад</button>
    {variant === 'topic' && <div className="eyebrow">ТЕМА {topic.code}</div>}
    <h1>{variant === 'random' ? 'Випадкові питання' : 'Налаштування питань'}</h1>
    {variant === 'topic' && <div className="settings-topic-summary"><h2>{topic.code}. {topic.title}</h2><TopicStatistics topic={topic} /></div>}
    <fieldset className="question-filter"><legend>Вибір запитань</legend>{[
      { value: 'all', label: 'Усі' }, { value: 'mistakes', label: 'Мої помилки' },
      { value: 'new', label: 'Нові (ще не пройдені)' }, { value: 'correct', label: 'Правильно пройдені' },
    ].map(item => <label key={item.value}><input type="radio" aria-label={item.label} name="question-filter" value={item.value} checked={item.value === filter} disabled={starting || !topic.filter_counts} onChange={() => onFilter?.(item.value as QuestionFilter)} /><span>{item.label}</span><small>{topic.filter_counts?.[item.value as QuestionFilter] ?? '…'}</small></label>)}</fieldset>
    <div className="question-quantity">
      <label htmlFor="question-quantity">Кількість запитань <output htmlFor="question-quantity">{count} із {maximum}</output></label>
      <input id="question-quantity" type="range" min={maximum ? 1 : 0} max={maximum} step={1} value={count} onChange={e => onSize(Number(e.target.value))} disabled={starting || maximum < 1} />
      <div className="quantity-limits"><span>{maximum ? 1 : 0}</span><span>{maximum}</span></div>
      <div className="quantity-presets">{choices.map(value => {
        const pressed = (!isTopic || maximum > 0) && selected === value;
        return <button key={value} className={pressed ? 'selected' : ''} aria-pressed={pressed} onClick={() => onSize(value)} disabled={starting || maximum < 1}>
          {value === 'all' ? 'Усі' : value}
        </button>;
      })}</div>
      {isTopic && maximum === 0 && <p className="topic-quantity-empty" role="status">За вибраним фільтром немає запитань. Виберіть інший фільтр.</p>}
    </div>
    {error && <Notice>{error}</Notice>}
    <button className="button primary full start-test" onClick={onStart} disabled={starting || maximum < 1}><Play size={19} />{starting ? 'ГОТУЄМО ТЕСТ…' : 'ПОЧАТИ ТЕСТ'}</button>
  </section>;
}
