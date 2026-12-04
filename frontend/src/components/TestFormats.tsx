import { Bookmark, BrainCircuit, History, Layers3, Search, Shuffle, TrendingDown, X } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import type { Topic } from '../types';
import { questionWord, topicWord } from '../labels';
import { MenuChevron, MenuIcon } from './MenuIcons';
import { ProLock, useProAccess } from './ProInterest';

const formats = [
  { title: 'Випадкові питання', text: 'Практика з різних тем.', icon: Shuffle },
  { title: '100 найпоширеніших помилок', text: 'Рейтинг за помилками.', icon: TrendingDown },
  { title: 'Закладки', text: '', icon: Bookmark },
  { title: 'Мої помилки', text: '', icon: History },
  { title: 'Повторення', text: '', icon: BrainCircuit, key: 'adaptive' },
  { title: 'Пошук запитань', text: 'За текстом або номером.', icon: Search },
];

function ComingSoon({ title, onClose, returnFocus }: { title: string; onClose: () => void; returnFocus: HTMLElement | null }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => { const dialog = ref.current; dialog?.showModal(); return () => { dialog?.close(); returnFocus?.focus(); }; }, [returnFocus]);
  return <dialog ref={ref} className="confirm-dialog coming-dialog" aria-labelledby="coming-title" onCancel={e => { e.preventDefault(); onClose(); }}><button className="dialog-close" aria-label="Закрити" onClick={onClose}><X size={20} /></button><h2 id="coming-title">{title}</h2><p>Цей формат ще готується. Зараз можна тренуватися за темами та перевіряти свої відповіді.</p><button className="button primary" autoFocus onClick={onClose}>Зрозуміло</button></dialog>;
}

export function TestFormats({ topics, onTopics, onCollection, onRandom,onSearch,onAdaptive,onResume }: { topics: Topic[]; onTopics: () => void; onCollection?: (kind: 'mistakes' | 'saved' | 'difficult') => void; onRandom?: () => void;onSearch?:()=>void;onAdaptive?:()=>void;onResume?:()=>void }) {
  const pro=useProAccess();
  const [comingSoon, setComingSoon] = useState<string | null>(null);
  const opener = useRef<HTMLButtonElement | null>(null);
  const available=(title:string)=>!!((onSearch&&title==='Пошук запитань')||(onRandom&&title==='Випадкові питання')||(onCollection&&['Мої помилки','Закладки','100 найпоширеніших помилок'].includes(title)));
  const personalCounts = topics.length && topics.every(t => t.filter_counts) ? { mistakes: topics.reduce((sum, t) => sum + t.filter_counts!.mistakes, 0), saved: topics.reduce((sum, t) => sum + t.filter_counts!.saved, 0) } : null;
  const questionTotal = topics.reduce((sum, topic) => sum + topic.question_count, 0);
  function showAvailability(title:string,trigger:HTMLButtonElement){
    opener.current=trigger;
    setComingSoon(title);
  }
  return <section className="formats-page" aria-labelledby="formats-title">
    <div className="formats-intro"><h1 id="formats-title">Як тренуємося сьогодні?</h1></div>
    {onResume&&<button className="button secondary practice-resume-button" onClick={onResume}>Продовжити незавершений тест</button>}
    <div className="format-list">
      <button className="format-row available" onClick={onTopics} aria-label="За темами"><span className="format-menu-icon"><MenuIcon icon={Layers3} /></span><span className="format-copy"><span className="format-title">Тести за темами</span><span className="feature-count">{topics.length ? `${topics.length} ${topicWord(topics.length)} · ${questionTotal.toLocaleString('uk-UA')} ${questionWord(questionTotal)}` : 'Теми з офіційного банку'}</span></span><MenuChevron /></button>
      {formats.map(({ title, text, icon: Icon, key }) => key==='adaptive' ? (
        <button type="button" className="format-row format-card" key={title}
          disabled={!pro.locked&&!onAdaptive} aria-haspopup={pro.locked?'dialog':undefined}
          onClick={pro.locked?()=>pro.open('ai_review','tests_home'):onAdaptive}>
          <span className="format-menu-icon"><MenuIcon icon={Icon} /></span>
          <span className="format-copy"><span className="format-title">{title}</span>
            {pro.locked?<span className="format-description">Доступ PRO</span>:!onAdaptive&&<span className="coming-tag">Бета-тестування</span>}</span>
          {pro.locked?<ProLock/>:onAdaptive&&<MenuChevron/>}
        </button>
      ) : <button className="format-row format-card" key={title} onClick={e => { if(onSearch&&title==='Пошук запитань')onSearch(); else if (onRandom && title === 'Випадкові питання') onRandom(); else if (onCollection && (title === 'Мої помилки' || title === 'Закладки' || title === '100 найпоширеніших помилок')) onCollection(title === '100 найпоширеніших помилок' ? 'difficult' : title === 'Мої помилки' ? 'mistakes' : 'saved'); else void showAvailability(title,e.currentTarget); }} aria-label={available(title)?title:`${title} — у розробці`}><span className="format-menu-icon"><MenuIcon icon={Icon} /></span><span className="format-copy"><span className="format-title">{title}</span>{text&&<span className="format-description">{text}</span>}{onCollection && personalCounts && (title === 'Мої помилки' || title === 'Закладки') && <span className="personal-format-count">{title === 'Мої помилки' ? `${personalCounts.mistakes} ${questionWord(personalCounts.mistakes)} із помилками` : `${personalCounts.saved} ${questionWord(personalCounts.saved)}`}</span>}{!available(title) && <span className="coming-tag">У розробці</span>}</span><MenuChevron /></button>)}
    </div>
    {comingSoon && <ComingSoon title={comingSoon} returnFocus={opener.current} onClose={() => setComingSoon(null)} />}
  </section>;
}
