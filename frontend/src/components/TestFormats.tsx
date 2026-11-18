import { Bookmark, BrainCircuit, ChevronRight, History, Layers3, Search, Shuffle, TrendingDown, X } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import type { Topic } from '../types';
import { questionWord, topicWord } from '../labels';

const formats = [
  { title: 'Випадкові питання', text: 'Практика з різних тем.', icon: Shuffle, color: 'cherry' },
  { title: '100 найпоширеніших помилок', text: 'Рейтинг за помилками.', icon: TrendingDown, color: 'wine' },
  { title: 'Закладки', text: '', icon: Bookmark, color: 'neutral' },
  { title: 'Мої помилки', text: '', icon: History, color: 'rose' },
  { title: 'Повторення (ШІ)', text: '', icon: BrainCircuit, color: 'wine' },
  { title: 'Пошук запитань', text: '', icon: Search, color: 'neutral' },
];

function ComingSoon({ title, onClose, returnFocus }: { title: string; onClose: () => void; returnFocus: HTMLElement | null }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => { const dialog = ref.current; dialog?.showModal(); return () => { dialog?.close(); returnFocus?.focus(); }; }, [returnFocus]);
  return <dialog ref={ref} className="confirm-dialog coming-dialog" aria-labelledby="coming-title" onCancel={e => { e.preventDefault(); onClose(); }}><button className="dialog-close" aria-label="Закрити" onClick={onClose}><X size={20} /></button><span className="coming-tag">У розробці</span><h2 id="coming-title">{title}</h2><p>Цей формат ще готується. Зараз можна тренуватися за темами та перевіряти свої відповіді.</p><button className="button primary" autoFocus onClick={onClose}>Зрозуміло</button></dialog>;
}

export function TestFormats({ topics, onTopics, onCollection, onRandom,onSearch }: { topics: Topic[]; onTopics: () => void; onCollection?: (kind: 'mistakes' | 'saved' | 'difficult') => void; onRandom?: () => void;onSearch?:()=>void }) {
  const [comingSoon, setComingSoon] = useState<string | null>(null);
  const opener = useRef<HTMLButtonElement | null>(null);
  const available=(title:string)=>!!((onSearch&&title==='Пошук запитань')||(onRandom&&title==='Випадкові питання')||(onCollection&&['Мої помилки','Закладки','100 найпоширеніших помилок'].includes(title)));
  const personalCounts = topics.length && topics.every(t => t.filter_counts) ? { mistakes: topics.reduce((sum, t) => sum + t.filter_counts!.mistakes, 0), saved: topics.reduce((sum, t) => sum + t.filter_counts!.saved, 0) } : null;
  const questionTotal = topics.reduce((sum, topic) => sum + topic.question_count, 0);
  return <section className="formats-page" aria-labelledby="formats-title">
    <div className="formats-intro"><h1 id="formats-title">Як тренуємося сьогодні?</h1></div>
    <div className="format-list">
      <button className="format-row available" onClick={onTopics} aria-label="За темами"><span className="format-icon red"><Layers3 size={27} aria-hidden="true" /></span><span className="format-copy"><span className="format-title">Тести за темами</span><span className="feature-count">{topics.length ? `${topics.length} ${topicWord(topics.length)} · ${questionTotal.toLocaleString('uk-UA')} ${questionWord(questionTotal)}` : 'Теми з офіційного банку'}</span></span><ChevronRight className="row-chevron" size={21} aria-hidden="true" /></button>
      {formats.map(({ title, text, icon: Icon, color }) => <button className="format-row format-card" key={title} onClick={e => { if(onSearch&&title==='Пошук запитань')onSearch(); else if (onRandom && title === 'Випадкові питання') onRandom(); else if (onCollection && (title === 'Мої помилки' || title === 'Закладки' || title === '100 найпоширеніших помилок')) onCollection(title === '100 найпоширеніших помилок' ? 'difficult' : title === 'Мої помилки' ? 'mistakes' : 'saved'); else { opener.current = e.currentTarget; setComingSoon(title); } }} aria-label={available(title)?title:`${title} — у розробці`}><span className={`format-icon ${color}`}><Icon size={26} aria-hidden="true" /></span><span className="format-copy"><span className="format-title">{title}</span>{text&&<span className="format-description">{text}</span>}{onCollection && personalCounts && (title === 'Мої помилки' || title === 'Закладки') && <span className="personal-format-count">{title === 'Мої помилки' ? `${personalCounts.mistakes} ${questionWord(personalCounts.mistakes)} із помилками` : `${personalCounts.saved} ${questionWord(personalCounts.saved)}`}</span>}{!available(title) && <span className="coming-tag">У розробці</span>}</span><ChevronRight className="row-chevron" size={21} aria-hidden="true" /></button>)}
    </div>
    {comingSoon && <ComingSoon title={comingSoon} returnFocus={opener.current} onClose={() => setComingSoon(null)} />}
  </section>;
}
