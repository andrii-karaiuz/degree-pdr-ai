import { useEffect, useState } from 'react';
import { accountCall } from '../accountApi';
import { practiceLabels } from '../learningAnalyticsLabels';
import { Loading, Notice } from './Shared';

type Run={
  id:string;mode:keyof typeof practiceLabels;topic?:string|null;started_at:string;finished_at:string|null;
  questions:number;answers:number;algorithm_version:string|null;finish_reason:string|null;
};
type Behavior={
  observed_questions:number;timed_answers:number;avg_active_ms:number|null;median_active_ms:number|null;skips:number|null;
  backwards:number|null;revisits:number|null;explanations:number|null;images:number|null;hovers:number|null;
  switches:number|null;hover_returns:number|null;hover_ms:number|null;mouse_supported:boolean|null;
};
type Aggregate={id:number;title:string;answers:number;correct:number};
type Overview={
  capture:'permitted'|'not_permitted'|'disabled';summary:{sessions:number;answers:number;correct:number;repeated_errors:number};
  behavior:Behavior;sessions:Run[];topics:Aggregate[];rules:Aggregate[];page:number;has_more:boolean;
};
type Item={
  position:number;source_key:string;question_id:number;topic:string;rule_ids:number[];
  selected_ordinal:number|null;is_correct:boolean|null;answered_at:string|null;
  prior_attempts:number|null;prior_errors:number|null;was_correct:boolean;
  views:number|null;active_ms:number|null;wall_ms:number|null;skips:number|null;backwards:number|null;revisits:number;
  explanations:number|null;explanation_ms:number|null;images:number|null;image_ms:number|null;image_ordinals:number[]|null;
  theory_opens:number|null;interruptions:number|null;returned_after_skip:boolean;answered_after_skip:boolean;
  mouse_supported:boolean|null;hover_ms:number|null;hovers:number|null;switches:number|null;hover_returns:number|null;
};
type Detail=Run&{items:Item[];page:number;has_more:boolean};
const date=new Intl.DateTimeFormat('uk-UA',{dateStyle:'medium',timeStyle:'short',timeZone:'Europe/Kyiv'});
const decimal=new Intl.NumberFormat('uk-UA',{maximumFractionDigits:1});
const seconds=(value:number|null)=>value===null?'Даних немає':`${decimal.format(value/1000)} с`;
const number=(value:number|null)=>value??'Даних немає';
const percent=(correct:number,answers:number)=>answers?`${decimal.format(correct/answers*100)} %`:'Даних немає';
const finishLabels:Record<string,string>={completed:'Завершено',third_error:'Третя помилка',timeout:'Сплив час',voluntary:'Завершено достроково'};

function MouseSummary({data}:{data:Pick<Behavior,'mouse_supported'|'hovers'|'switches'|'hover_returns'|'hover_ms'>}){
  if(data.mouse_supported===null)return <p>Миша — даних немає.</p>;
  if(!data.mouse_supported)return <p>Миша — пристрій не підтримує наведення.</p>;
  return <p>Миша — наведень {data.hovers??0}, переходів між варіантами {data.switches??0}, повернень {data.hover_returns??0}. Час наведення — {seconds(data.hover_ms??0)}.</p>;
}

function Pager({page,more,onChange}:{page:number;more:boolean;onChange:(page:number)=>void}){
  if(page===1&&!more)return null;
  return <div className="admin-actions"><button className="button secondary" disabled={page===1} onClick={()=>onChange(page-1)}>Попередня сторінка</button>
    <span>Сторінка {page}</span><button className="button secondary" disabled={!more} onClick={()=>onChange(page+1)}>Наступна сторінка</button></div>;
}

function QuestionDetails({row}:{row:Item}){
  const result=row.is_correct===null?'Без відповіді':row.is_correct?'Правильно':'Помилка';
  return <li><strong>{row.position}. № {row.source_key} · {result}</strong>
    <p className="cabinet-muted">{row.topic}{row.rule_ids.length?` · Правила ПДР: ${row.rule_ids.join(', ')}`:''}</p>
    {row.answered_at&&<p>Варіант {row.selected_ordinal} · {date.format(new Date(row.answered_at))}.
      {row.prior_errors&&!row.is_correct?' Є попередні помилки.':''}{row.was_correct&&!row.is_correct?' Раніше відповідь була правильною.':''}</p>}
    {row.views===null?<p className="cabinet-muted">Додаткових даних про запитання немає.</p>:<>
      <p>Активний час — {seconds(row.active_ms)}. Загальний — {seconds(row.wall_ms)}.</p>
      <p>Пропусків — {number(row.skips)}. Переходів назад — {number(row.backwards)}. Повторних відкриттів — {row.revisits}.</p>
      {row.returned_after_skip&&<p>{row.answered_after_skip?'Після пропуску повернувся й відповів.':'Після пропуску повернувся до запитання.'}</p>}
      <p>Пояснення — {number(row.explanations)}{row.explanations&&row.is_correct!==null?` після ${row.is_correct?'правильної відповіді':'помилки'}`:''}. Активний перегляд — {seconds(row.explanation_ms)}.</p>
      <p>Збільшення ілюстрацій — {number(row.images)}{row.image_ordinals?.length?` (№ ${row.image_ordinals.join(', ')})`:''}. Активний перегляд — {seconds(row.image_ms)}.</p>
      <p>Переходів до теорії — {number(row.theory_opens)}. Переривань — {number(row.interruptions)}.</p>
      <MouseSummary data={row}/>
    </>}
  </li>;
}

export function AdminLearningAnalytics({identity}:{identity:string}){
  const [open,setOpen]=useState(false),[run,setRun]=useState<string|null>(null);
  const [page,setPage]=useState(1),[questionPage,setQuestionPage]=useState(1);
  const [summary,setSummary]=useState<Overview>(),[detail,setDetail]=useState<Detail>();
  const [error,setError]=useState(''),[revision,retry]=useState(0);
  useEffect(()=>{
    if(!open)return;
    let alive=true;
    setError('');
    const root='/admin/users/'+identity+'/learning-analytics';
    if(run){
      setDetail(undefined);
      void accountCall<Detail>(root+'/'+run+'?page='+questionPage).then(data=>{if(alive)setDetail(data);})
        .catch(reason=>{if(alive)setError(reason.message);});
    }else{
      void accountCall<Overview>(root+'?page='+page).then(data=>{if(alive)setSummary(data);})
        .catch(reason=>{if(alive)setError(reason.message);});
    }
    return()=>{alive=false;};
  },[identity,open,run,page,questionPage,revision]);
  return <section className="admin-user-section admin-learning" aria-labelledby="admin-learning-title">
    <h3 id="admin-learning-title">Навчальна аналітика</h3>
    {!open?<button className="button secondary" onClick={()=>setOpen(true)}>Переглянути аналітику</button>:<>
      {run&&<button className="back-link" onClick={()=>{setRun(null);setQuestionPage(1);}}>До списку сесій</button>}
      {error?<Notice retry={()=>retry(value=>value+1)}>{error}</Notice>:run?detail?<>
        <h4>{practiceLabels[detail.mode]} · {date.format(new Date(detail.started_at))}</h4>
        <p>{detail.finished_at?(finishLabels[detail.finish_reason??'']??'Завершено'):'Незавершена сесія'} · Відповідей {detail.answers} із {detail.questions}
          {detail.finished_at?` · Без відповіді: ${detail.questions-detail.answers}`:''}{detail.algorithm_version?` · ${detail.algorithm_version}`:''}</p>
        <ul className="admin-learning-questions">{detail.items.map(row=><QuestionDetails key={row.question_id} row={row}/>)}</ul>
        <Pager page={detail.page} more={detail.has_more} onChange={setQuestionPage}/>
      </>:<Loading text="Завантажуємо запитання…"/>:summary?<>
        <dl className="admin-facts">
          <div><dt>Навчальні сесії</dt><dd>{summary.summary.sessions}</dd></div>
          <div><dt>Відповіді</dt><dd>{summary.summary.answers}</dd></div>
          <div><dt>Точність</dt><dd>{percent(summary.summary.correct,summary.summary.answers)}</dd></div>
          <div><dt>Повторні помилки</dt><dd>{summary.summary.repeated_errors}</dd></div>
        </dl>
        <p className="cabinet-muted">{summary.capture==='disabled'?'Збір додаткових даних вимкнено.':summary.capture==='not_permitted'?'Збір додаткових даних не дозволено.':'Є чинна згода на додаткову аналітику.'}</p>
        {!summary.behavior.observed_questions?<p>Додаткових даних немає.</p>:<>
          <dl className="admin-facts">
            <div><dt>Середній активний час</dt><dd>{seconds(summary.behavior.avg_active_ms)}</dd></div>
            <div><dt>Медіанний активний час</dt><dd>{seconds(summary.behavior.median_active_ms)}</dd></div>
            <div><dt>Відповіді з виміряним часом</dt><dd>{summary.behavior.timed_answers}</dd></div>
            <div><dt>Пропуски</dt><dd>{number(summary.behavior.skips)}</dd></div>
            <div><dt>Переходи назад</dt><dd>{number(summary.behavior.backwards)}</dd></div>
            <div><dt>Повторні відкриття</dt><dd>{number(summary.behavior.revisits)}</dd></div>
            <div><dt>Відкриті пояснення</dt><dd>{number(summary.behavior.explanations)}</dd></div>
            <div><dt>Збільшення ілюстрацій</dt><dd>{number(summary.behavior.images)}</dd></div>
          </dl><MouseSummary data={summary.behavior}/>
        </>}
        {(['topics','rules'] as const).map(key=>summary[key].length>0&&<details key={key}><summary>{key==='topics'?'За темами':'За підтвердженими правилами ПДР'}</summary>
          <ul>{summary[key].map(item=><li key={item.id}>{item.title} · {item.correct} із {item.answers} правильно</li>)}</ul>
        </details>)}
        <h4>Навчальні сесії</h4>
        {summary.sessions.length?<ul className="admin-learning-list">{summary.sessions.map(item=><li key={item.id}>
          <button className="button secondary" onClick={()=>{setRun(item.id);setQuestionPage(1);}}>
            <strong>{item.topic??practiceLabels[item.mode]} · {date.format(new Date(item.started_at))}</strong>
            <small>{item.answers} із {item.questions} · {item.finished_at?'Завершено':'Незавершена сесія'}</small>
          </button>
        </li>)}</ul>:<p>Навчальних сесій ще немає.</p>}
        <Pager page={summary.page} more={summary.has_more} onChange={setPage}/>
      </>:<Loading text="Завантажуємо аналітику…"/>}
      <button className="text-button" onClick={()=>{setOpen(false);setRun(null);setQuestionPage(1);}}>Закрити аналітику</button>
    </>}
  </section>;
}
