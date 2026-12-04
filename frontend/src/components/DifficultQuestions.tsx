import { ArrowLeft, ChevronRight, Play } from 'lucide-react';
import { useEffect, useState } from 'react';
import { fetchDifficultQuestions } from '../api';
import type { DifficultyList, Topic } from '../types';
import { Loading, Notice } from './Shared';

export function DifficultQuestions({onBack,onStart,starting,startError,collection='main',onCollectionChange,provider=fetchDifficultQuestions,local=false}:{
  onBack:()=>void;onStart:(topic:Topic,ids:number[])=>void;starting:boolean;startError:string;
  collection?:'main'|'author';onCollectionChange:(collection:'main'|'author')=>void;provider?:typeof fetchDifficultQuestions;local?:boolean;
}){
  const [data,setData]=useState<DifficultyList|null>(null),[loading,setLoading]=useState(true),[error,setError]=useState(''),[retry,setRetry]=useState(0);
  useEffect(()=>{
    const controller=new AbortController();setLoading(true);setError('');setData(null);
    provider(controller.signal,collection).then(value=>{if(!controller.signal.aborted)setData(value);})
      .catch(e=>{if(!controller.signal.aborted)setError(e instanceof Error?e.message:'Не вдалося завантажити рейтинг.');})
      .finally(()=>{if(!controller.signal.aborted)setLoading(false);});
    return()=>controller.abort();
  },[retry,collection,provider]);
  const additional=collection==='author',title=additional?'Додаткові 100 запитань автошколи':'Основні 100';
  function start(ids:number[]){onStart({id:0,code:'',title,question_count:ids.length},ids);}
  return <section className="question-collection" data-screen={additional?'author':'difficult'}>
    <button className="back-link" onClick={()=>additional?onCollectionChange('main'):onBack()}><ArrowLeft size={16}/>{additional?'До основних 100':'Назад'}</button>
    <h1>100 найпоширеніших помилок</h1>
    {local&&<p className="lead">Збережена добірка з навчального пакета.</p>}
    <div className="ranking-tabs" role="tablist" aria-label="Добірка запитань" onKeyDown={e=>{
      if(starting||!['ArrowLeft','ArrowRight','Home','End'].includes(e.key))return;
      e.preventDefault();const next=e.key==='Home'?'main':e.key==='End'?'author':additional?'main':'author';
      onCollectionChange(next);requestAnimationFrame(()=>document.getElementById(`ranking-tab-${next}`)?.focus());
    }}>{(['main','author'] as const).map(value=><button key={value} id={`ranking-tab-${value}`} type="button" role="tab" aria-selected={collection===value} aria-controls="ranking-panel" tabIndex={collection===value?0:-1} disabled={starting} onClick={()=>onCollectionChange(value)}>{value==='main'?'Основні 100':'Додаткові 100 від автошколи'}</button>)}</div>
    <div id="ranking-panel" role="tabpanel" aria-labelledby={`ranking-tab-${collection}`}>
    {error&&<Notice retry={()=>setRetry(n=>n+1)}>{error}</Notice>}{startError&&<Notice>{startError}</Notice>}
    {loading?<Loading/>:data&&!error?<>
      <button className="button primary ranking-start-all" disabled={!data.total||starting} onClick={()=>start(data.items.map(q=>q.id))}><Play size={17}/>{starting?'Готуємо…':'Пройти всі'}</button>
      {data.total<100&&<p className="collection-shortfall">До повної сотні бракує {100-data.total} запитань.</p>}
      {!!data.items.length&&<div className="collection-list">{data.items.map((q,index)=><article key={q.id}><button className="collection-question" disabled={starting} onClick={()=>start([q.id])}>
        <span className="question-source">№ {q.ranking.position??index+1} · {q.source_key}</span><strong>{q.body}</strong>
        {!local&&!additional&&<small>Складність: {(q.ranking.current_score??0).toFixed(1)}</small>}
        <span className="text-button">Пройти запитання <ChevronRight size={16}/></span>
      </button></article>)}</div>}
    </>:null}
    </div>
  </section>;
}
