import { useEffect, useState } from 'react';
import { Flame, Info } from 'lucide-react';
import { accountCall } from '../accountApi';

type Streak = {date:string;qualified_today:boolean;streak:number};
const plurals=new Intl.PluralRules('uk');

function days(count:number) {
  const form=plurals.select(count);
  if (count===1) return '1 день';
  return `${count} ${form==='one'?'день':form==='few'?'дні':'днів'} поспіль`;
}

export function LearningStreak({revision}:{revision:number}) {
  const [summary,setSummary]=useState<Streak>();
  useEffect(()=>{
    let version=0;
    function load(){
      const request=++version;
      void accountCall<Streak>('/learning-streak').then(data=>{
        if(request===version)setSummary(data);
      }).catch(()=>{});
    }
    function wake(){if(document.visibilityState==='visible')load();}
    load();
    const timer=window.setInterval(wake,15_000);
    window.addEventListener('focus',wake);
    document.addEventListener('visibilitychange',wake);
    return ()=>{
      version++;window.clearInterval(timer);window.removeEventListener('focus',wake);
      document.removeEventListener('visibilitychange',wake);
    };
  },[revision]);
  if (!summary) return null;
  return <div className="learning-streak" data-qualified={summary.qualified_today}>
    <Flame className="learning-streak-flame" size={19} aria-hidden="true"/>
    <strong>{days(summary.streak)}</strong>
    <details>
      <summary aria-label="Як зараховується день навчання?"><Info size={17} aria-hidden="true"/></summary>
      <div className="learning-streak-help">
        <strong>Як зараховується день навчання?</strong>
        <p>Достатньо виконати одну дію:</p>
        <ul>
          <li>Відповісти на 10 запитань.</li>
          <li>Завершити тренувальний іспит.</li>
          <li>Запустити відеолекцію.</li>
          <li>Читати ПДР протягом 3 хвилин.</li>
        </ul>
        <p>Навчайтеся щодня, щоб продовжувати серію.</p>
      </div>
    </details>
  </div>;
}
