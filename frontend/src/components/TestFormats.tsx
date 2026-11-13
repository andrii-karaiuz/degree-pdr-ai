import { Bookmark, BrainCircuit, ChevronRight, History, Layers3, Search, Shuffle, TrendingDown, X } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import type { Topic } from '../types';
import { questionWord, topicWord } from '../labels';

const formats = [
  { title: 'Випадкові питання', text: 'Практика з різних тем в одному тренуванні.', icon: Shuffle, color: 'cherry' },
  { title: 'Найпоширеніші помилки', text: 'Більше уваги складним дорожнім ситуаціям.', icon: TrendingDown, color: 'wine' },
  { title: 'Збережені питання', text: 'Важливі запитання завжди під рукою.', icon: Bookmark, color: 'neutral' },
  { title: 'Мої помилки', text: 'Повертайтеся до того, що варто повторити.', icon: History, color: 'rose' },
  { title: 'Повторення (ШІ)', text: 'Персональні рекомендації для навчання.', icon: BrainCircuit, color: 'wine' },
  { title: 'Пошук питань', text: 'Швидкий пошук потрібного запитання.', icon: Search, color: 'neutral' },
];

function ComingSoon({ title, onClose, returnFocus }: { title: string; onClose: () => void; returnFocus: HTMLElement | null }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => { const dialog = ref.current; dialog?.showModal(); return () => { dialog?.close(); returnFocus?.focus(); }; }, [returnFocus]);
  return <dialog ref={ref} className="confirm-dialog coming-dialog" aria-labelledby="coming-title" onCancel={e => { e.preventDefault(); onClose(); }}><button className="dialog-close" aria-label="Закрити" onClick={onClose}><X size={20} /></button><span className="coming-tag">У розробці</span><h2 id="coming-title">{title}</h2><p>Цей формат ще готується. Зараз можна тренуватися за темами та перевіряти свої відповіді.</p><button className="button primary" autoFocus onClick={onClose}>Зрозуміло</button></dialog>;
}

export function TestFormats({ topics, onTopics, onCollection }: { topics: Topic[]; onTopics: () => void; onCollection?: (kind: 'mistakes' | 'saved') => void }) {
  const [comingSoon, setComingSoon] = useState<string | null>(null);
  const opener = useRef<HTMLButtonElement | null>(null);
  const total = topics.reduce((sum, t) => sum + t.question_count, 0);
  const personalCounts = topics.length && topics.every(t => t.filter_counts) ? { mistakes: topics.reduce((sum, t) => sum + t.filter_counts!.mistakes, 0), saved: topics.reduce((sum, t) => sum + t.filter_counts!.saved, 0) } : null;
  return <section className="formats-page" aria-labelledby="formats-title">
    <div className="formats-intro"><div className="eyebrow">КРОК ЗА КРОКОМ ДО ВПЕВНЕНОСТІ</div><h1 id="formats-title">Як тренуємося сьогодні?</h1><p>Оберіть свій формат підготовки до іспиту.</p></div>
    <div className="format-list">
      <button className="format-row available" onClick={onTopics} aria-label="За темами"><span className="format-icon red"><Layers3 size={27} aria-hidden="true" /></span><span className="format-copy"><span className="format-title">За темами</span><span className="format-description">Вивчайте правила та перевіряйте знання послідовно.</span><span className="feature-count">{topics.length ? `${topics.length} ${topicWord(topics.length)} · ${total.toLocaleString('uk-UA')} ${questionWord(total)}` : 'Теми з офіційного банку'}</span></span><ChevronRight className="row-chevron" size={21} aria-hidden="true" /></button>
      {formats.map(({ title, text, icon: Icon, color }) => <button className="format-row format-card" key={title} onClick={e => { if (onCollection && (title === 'Мої помилки' || title === 'Збережені питання')) onCollection(title === 'Мої помилки' ? 'mistakes' : 'saved'); else { opener.current = e.currentTarget; setComingSoon(title); } }} aria-label={onCollection && (title === 'Мої помилки' || title === 'Збережені питання') ? title : `${title} — у розробці`}><span className={`format-icon ${color}`}><Icon size={26} aria-hidden="true" /></span><span className="format-copy"><span className="format-title">{title}</span><span className="format-description">{text}</span>{onCollection && personalCounts && (title === 'Мої помилки' || title === 'Збережені питання') && <span className="personal-format-count">{title === 'Мої помилки' ? `${personalCounts.mistakes} ${questionWord(personalCounts.mistakes)} із помилками` : `${personalCounts.saved} ${questionWord(personalCounts.saved)}`}</span>}{!(onCollection && (title === 'Мої помилки' || title === 'Збережені питання')) && <span className="coming-tag">У розробці</span>}</span><ChevronRight className="row-chevron" size={21} aria-hidden="true" /></button>)}
    </div><p className="formats-footnote">Навчайтеся у своєму темпі. Почніть з однієї теми.</p>
    {comingSoon && <ComingSoon title={comingSoon} returnFocus={opener.current} onClose={() => setComingSoon(null)} />}
  </section>;
}
