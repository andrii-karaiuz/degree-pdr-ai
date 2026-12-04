import { useEffect, useRef, useState } from 'react';
import type { AccountAccess } from '../api';
import { accountCall } from '../accountApi';
import { questionLink } from '../questionLinks';
import { ruleLink, videoLink } from '../theory';
import { AdminConfirmation } from './AdminConfirmation';
import { Notice } from './Shared';
import { ReviewThematicEditor } from './ReviewThematicEditor';
import { ReviewSemanticEditor } from './ReviewSemanticEditor';

type Readiness = 'confirmed' | 'needs_review' | 'not_found';
type Row = {id:number;source_key:string;body:string;study_topic:string;readiness:Readiness;
  mistakes:number;confirmed_count:number;candidate_count:number;media_issue:boolean};
type Queue = {items:Row[];total:number;offset:number;limit:number};
type RuleResult = {block_id:number;locator:string;title:string;section_number:number};
type Artwork = {id:number;title:string;status:string;url:string|null;source_url:string;permission_url:string|null;
  copyright_holder:string;usage_permission:string;question_role:Kind|null};
type Rule = RuleResult & {body:string;block_sha256:string;number:string|null;source_anchor:string|null;source_url:string;
  edition_date:string;illustrations:Artwork[]};
type Decision = 'verified' | 'candidate' | 'excluded';
type Kind = 'primary' | 'additional';
type Suggestion = {signals:{citation:string|null;exact_term:string|null;same_section:boolean;score:number;
  question_words:string[];key_words:string[];explanation_words:string[];editorial_caution?:string|null}};
type LinkStatus = 'verified' | 'automatic' | 'editorial_reviewed' | 'needs_review' | 'excluded';
type Link = {rule:Rule;kind:Kind;status:LinkStatus;rationale:string;origin:string;suggestion?:Suggestion};
type Clip = {id:number;video_id:number;title:string;start_seconds:number;end_seconds:number|null;
  rule_ids:number[];verified_rule_ids:number[];boundaries_recorded:boolean;status:'verified'|'pending'|'invalid_bounds'|'availability_unconfirmed'};
type Detail = Pick<Row,'id'|'source_key'|'body'|'study_topic'|'readiness'> & {
  question_sha256:string;images:{id:number;url:string}[];explanation:string;author_note:{text:string;source_title:string;source_url:string}|null;
  options:{ordinal:number;body:string;is_correct:boolean}[];links:Link[];videos:Clip[];rationale:string;editorial_no_direct_rule:boolean};
type Draft = {rule:Rule;kind:Kind;status:Decision;rationale:string;content_checked:boolean};

const readiness:Record<Readiness,string> = {
  confirmed:'Готове до повторення з теорією',
  needs_review:'Потребує перевірки',
  not_found:'Без підтвердженої теорії',
};
const linkStatuses:Record<LinkStatus,string> = {
  verified:'Підтверджено для навчання',
  automatic:'Автоматична пропозиція',
  editorial_reviewed:'Редакційний запис потребує оновлення доказів',
  needs_review:'Потребує перевірки',
  excluded:'Відхилено',
};
const kinds = {primary:'Основний',additional:'Додатковий'};
const videoStatuses = {
  verified:'Є запис змістової перевірки й таймкодів',
  pending:'Зміст або таймкоди очікують перевірки',
  invalid_bounds:'Некоректні таймкоди',
  availability_unconfirmed:'Доступність не підтверджено',
};
const clock = (seconds:number) => [Math.floor(seconds/60),String(seconds%60).padStart(2,'0')].join(':');

function AutomaticReason({suggestion:{signals}}:{suggestion:Suggestion}) {
  return <ul className="review-mapping-signals">
    {signals.citation&&<li>Згадка пункту {signals.citation}</li>}
    {signals.exact_term&&<li>Точний термін «{signals.exact_term}»</li>}
    {signals.same_section&&<li>Той самий розділ ПДР</li>}
    {signals.question_words.length>0&&<li>Спільні слова в запитанні: {signals.question_words.join(', ')}</li>}
    {signals.key_words.length>0&&<li>У правильній відповіді: {signals.key_words.join(', ')}</li>}
    {signals.explanation_words.length>0&&<li>У поясненні: {signals.explanation_words.join(', ')}</li>}
    <li>Оцінка пошуку {signals.score.toLocaleString('uk-UA')}</li>
    {signals.editorial_caution&&<li><strong>Зауваження до збігу.</strong> {signals.editorial_caution}</li>}
  </ul>;
}

function RuleEvidence({rule}:{rule:Rule}) {
  const source=rule.source_url+(rule.source_anchor?'#'+encodeURIComponent(rule.source_anchor):'');
  return <>
    <blockquote className="review-mapping-norm">{rule.body}</blockquote>
    <div className="admin-actions">
      <a href={ruleLink(rule.section_number,rule.locator)} target="_blank" rel="noreferrer">Відкрити правило</a>
      <a href={source} target="_blank" rel="noreferrer">Джерело ПДР · {rule.edition_date}</a>
    </div>
    {rule.illustrations.length>0&&<details className="review-mapping-subsection">
      <summary>Ілюстрації правила ({rule.illustrations.length})</summary>
      <ul className="admin-moderation-list review-mapping-art">
        {rule.illustrations.map(item=><li key={item.id}>
          {item.url&&<a href={item.url} target="_blank" rel="noreferrer"><img src={item.url} alt={item.title} loading="lazy"/></a>}
          <div><strong>{item.title}</strong>
            <small>{!item.url?'Немає доступної схваленої копії':item.question_role==='primary'?'Основна для запитання':
              item.question_role==='additional'?'Додаткова для запитання':'Ілюстрація правила'}</small>
            <small>{item.copyright_holder} · {item.usage_permission}</small>
            <a href={item.permission_url||item.source_url} target="_blank" rel="noreferrer">Джерело та умови використання</a>
          </div>
        </li>)}
      </ul>
    </details>}
  </>;
}

export function ReviewMappingEditor({account,onAccount}:{account:AccountAccess;onAccount:(account:AccountAccess)=>void}) {
  const [thematicOpened,setThematicOpened]=useState(false);
  const [semanticOpened,setSemanticOpened]=useState(false);
  const [search,setSearch]=useState('');
  const [status,setStatus]=useState<'all'|Readiness>('all');
  const [offset,setOffset]=useState(0);
  const [queue,setQueue]=useState<Queue>();
  const [selected,setSelected]=useState<number>();
  const [detail,setDetail]=useState<Detail>();
  const [draft,setDraft]=useState<Draft>();
  const [ruleSearch,setRuleSearch]=useState('');
  const [rules,setRules]=useState<RuleResult[]>([]);
  const [adding,setAdding]=useState(false);
  const [error,setError]=useState('');
  const [notice,setNotice]=useState('');
  const [version,refresh]=useState(0);
  const [busy,setBusy]=useState(false);
  const [loading,setLoading]=useState(false);
  const draftBlock=draft?.rule.block_id;
  const editor=useRef<HTMLElement>(null);
  const questionHeader=useRef<HTMLHeadingElement>(null);
  const questionId=detail?.id;

  useEffect(()=>{
    if(draftBlock!==undefined)editor.current?.scrollIntoView({block:'nearest'});
  },[draftBlock]);
  useEffect(()=>{
    if(questionId!==undefined)questionHeader.current?.focus();
  },[questionId]);

  useEffect(()=>{
    if(selected!==undefined)return;
    let active=true;
    const timer=window.setTimeout(()=>{
      setLoading(true);
      const params=new URLSearchParams({q:search.trim(),status,offset:String(offset)});
      void accountCall<Queue>('/review/mapping?'+params)
        .then(result=>{if(active){setQueue(result);setError('');}})
        .catch(e=>{if(active)setError((e as Error).message);})
        .finally(()=>{if(active)setLoading(false);});
    },search?180:0);
    return()=>{active=false;window.clearTimeout(timer);};
  },[search,status,offset,version,selected]);

  useEffect(()=>{
    if(selected===undefined)return;
    let active=true;
    void accountCall<Detail>('/review/mapping/question/'+selected)
      .then(result=>{if(active){setDetail(result);setError('');}})
      .catch(e=>{if(active)setError((e as Error).message);});
    return()=>{active=false;};
  },[selected,version]);

  useEffect(()=>{
    if(!adding||!ruleSearch.trim())return;
    let active=true;
    const timer=window.setTimeout(()=>{
      void accountCall<{rules:RuleResult[]}>('/review/mapping/rules?'+new URLSearchParams({q:ruleSearch.trim()}))
        .then(result=>{if(active)setRules(result.rules);})
        .catch(e=>{if(active)setError((e as Error).message);});
    },180);
    return()=>{active=false;window.clearTimeout(timer);};
  },[adding,ruleSearch]);

  function reviewLink(link:Link) {
    setAdding(false);
    setNotice('');
    setDraft({rule:link.rule,kind:link.kind,status:link.status==='verified'||link.status==='excluded'?link.status:'candidate',
      rationale:link.origin==='editorial'&&link.status!=='verified'?'':link.rationale,content_checked:false});
  }

  async function selectRule(blockId:number) {
    try {
      const rule=await accountCall<Rule>('/review/mapping/rules/'+blockId);
      setDraft({rule,kind:detail?.links.some(link=>link.status==='verified')?'additional':'primary',
        status:'candidate',rationale:'',content_checked:false});
      setAdding(false);
    }catch(e){setError((e as Error).message);}
  }

  async function save() {
    if(!draft||!detail)return;
    setBusy(true);setError('');setNotice('');
    try {
      await accountCall('/review/mapping/'+draft.rule.block_id,'PUT',{
        question_id:detail.id,kind:draft.kind,status:draft.status,rationale:draft.rationale.trim(),
        question_sha256:detail.question_sha256,block_sha256:draft.rule.block_sha256,content_checked:draft.content_checked,
      });
      setDraft(undefined);
      setNotice('Відповідність збережено');
      refresh(v=>v+1);
    }catch(e){setError((e as Error).message);}finally{setBusy(false);}
  }

  return <section className="admin-users review-mapping" aria-label="Відповідності теорії та запитань">
    {selected===undefined?<div>
      <details className="review-mapping-subsection" onToggle={event=>{if(event.currentTarget.open)setSemanticOpened(true);}}>
        <summary>Змістові групи правил</summary>
        {semanticOpened&&<ReviewSemanticEditor account={account} onAccount={onAccount}/>}
      </details>
      <details className="review-mapping-subsection" onToggle={event=>{if(event.currentTarget.open)setThematicOpened(true);}}>
        <summary>Тематичні навчальні матеріали</summary>
        {thematicOpened&&<ReviewThematicEditor account={account} onAccount={onAccount}
          onQuestion={id=>{setSelected(id);setError('');setNotice('');}}/>}
      </details>
      <div className="admin-fields review-mapping-filters">
        <label>Пошук за ID, номером або текстом<input type="search" value={search}
          onChange={e=>{setSearch(e.target.value);setOffset(0);}}/></label>
        <label>Готовність<select value={status} onChange={e=>{setStatus(e.target.value as 'all'|Readiness);setOffset(0);}}>
          <option value="all">Усі запитання</option><option value="needs_review">На перевірку</option>
          <option value="confirmed">Підтверджено</option><option value="not_found">Зв’язок не знайдено</option>
        </select></label>
      </div>
      {queue?.items.length?<ul className="admin-moderation-list review-mapping-queue" aria-busy={loading}>
        {queue.items.map(item=><li key={item.id}>
          <button type="button" className="text-button" onClick={()=>{setSelected(item.id);setError('');setNotice('');}}>
            № {item.source_key} · ID {item.id} · {item.body}
          </button>
          <small>{readiness[item.readiness]}{item.confirmed_count>0&&` · Правил: ${item.confirmed_count}`}
            {item.candidate_count>0&&` · На перевірку: ${item.candidate_count}`}
            {item.mistakes>0&&` · Помилок: ${item.mistakes}`}{item.media_issue&&' · Відео потребує уваги'}</small>
        </li>)}
      </ul>:<p className="admin-empty">{queue&&!loading?'За цим пошуком запитань немає.':'Завантажуємо чергу перевірки…'}</p>}
      {queue&&queue.total>queue.limit&&<nav className="admin-actions admin-pagination" aria-label="Сторінки черги перевірки">
        <button type="button" className="button secondary" disabled={loading||queue.offset===0}
          onClick={()=>setOffset(Math.max(0,queue.offset-queue.limit))}>Попередня</button>
        <span>{queue.offset+1}–{Math.min(queue.offset+queue.limit,queue.total)} із {queue.total}</span>
        <button type="button" className="button secondary" disabled={loading||queue.offset+queue.limit>=queue.total}
          onClick={()=>setOffset(queue.offset+queue.limit)}>Наступна</button>
      </nav>}
    </div>:<>
      <button type="button" className="text-button" onClick={()=>{
        setSelected(undefined);setDetail(undefined);setDraft(undefined);setAdding(false);setError('');setNotice('');
      }}>← До черги перевірки</button>
      {detail?<div className="review-mapping-detail">
        <h3 ref={questionHeader} tabIndex={-1}>Запитання № {detail.source_key} · ID {detail.id}</h3>
        <small className="admin-hint">{detail.study_topic} · {readiness[detail.readiness]}</small>
        <p>{detail.body}</p>
        {detail.images.length>0&&<div className="review-mapping-question-images">
          {detail.images.map(image=><a key={image.id} href={image.url} target="_blank" rel="noreferrer">
            <img src={image.url} alt="Ілюстрація до запитання"/>
          </a>)}
        </div>}
        <ol className="review-mapping-options">{detail.options.map(option=><li key={option.ordinal} value={option.ordinal}>
          {option.body} {option.is_correct&&<strong>✓ Правильна відповідь у банку</strong>}
        </li>)}</ol>
        <a href={questionLink(detail.source_key)} target="_blank" rel="noreferrer">Відкрити запитання</a>
        <details className="review-mapping-subsection" open>
          <summary>Пояснення та редакційні докази</summary>
          {detail.explanation?<p>{detail.explanation}</p>:<p className="admin-hint">Опублікованого пояснення немає.</p>}
          {detail.author_note&&<p>{detail.author_note.text} <a href={detail.author_note.source_url} target="_blank" rel="noreferrer">{detail.author_note.source_title}</a></p>}
          {detail.rationale&&<p className="admin-hint">{detail.rationale}</p>}
        </details>
        <section className="review-mapping-subsection" aria-label="Нормативні зв’язки">
          <h3>Нормативні зв’язки</h3>
          {detail.links.length===0&&<p className="admin-hint">Підтверджених правил і кандидатів поки немає.</p>}
          {detail.links.map(link=><details key={link.rule.block_id}>
            <summary>{link.rule.title} · {linkStatuses[link.status]}{link.status==='verified'&&` · ${kinds[link.kind]}`}</summary>
            {link.rationale&&<p>{link.rationale}</p>}
            {link.suggestion&&<AutomaticReason suggestion={link.suggestion}/>}
            <RuleEvidence rule={link.rule}/>
            <button type="button" className="text-button review-mapping-edit" onClick={()=>reviewLink(link)}>Перевірити зв’язок</button>
          </details>)}
        </section>
        <section className="review-mapping-subsection" aria-label="Відеофрагменти">
          <h3>Відеофрагменти</h3>
          {detail.videos.length>0?<ul className="admin-moderation-list review-mapping-queue">{detail.videos.map(video=><li key={video.id}>
            {video.status==='invalid_bounds'?<span>{video.title}</span>:
              <a href={videoLink(video.video_id,video.start_seconds,video.end_seconds)} target="_blank" rel="noreferrer">
                {video.title} · {clock(video.start_seconds)}{video.end_seconds!==null&&`–${clock(video.end_seconds)}`}
              </a>}
            <small>{videoStatuses[video.status]}{video.boundaries_recorded&&video.status!=='verified'&&' · Є запис перевірки меж'}</small>
            {video.rule_ids.length>0&&<small>Правила: {video.rule_ids.map(id=>detail.links.find(link=>link.rule.block_id===id)?.rule.title||`ID ${id}`).join(', ')}</small>}
          </li>)}</ul>:<p className="admin-hint">Прив’язаних фрагментів немає.</p>}
        </section>
        <button type="button" className="text-button" onClick={()=>{
          setAdding(value=>!value);setRules([]);setRuleSearch('');setDraft(undefined);setNotice('');
        }}>{adding?'Закрити пошук правил':'Додати інший зв’язок'}</button>
        {adding&&<div className="admin-fields review-mapping-subsection">
          <label>Пошук пункту ПДР<input type="search" value={ruleSearch} onChange={e=>{setRules([]);setRuleSearch(e.target.value);}}/></label>
          {rules.length>0&&<ul className="admin-moderation-list">{rules.map(rule=><li key={rule.block_id}>
            <button type="button" className="text-button" disabled={detail.links.some(link=>link.rule.block_id===rule.block_id)}
              onClick={()=>void selectRule(rule.block_id)}>Розділ {rule.section_number} · {rule.title}</button>
          </li>)}</ul>}
        </div>}
        {draft&&<section ref={editor} className="admin-confirmation" aria-label="Редагування відповідності">
          <h3>Перевірка правила {draft.rule.title}</h3>
          {!detail.links.some(link=>link.rule.block_id===draft.rule.block_id)&&<RuleEvidence rule={draft.rule}/>}
          <form className="admin-fields" onSubmit={event=>{event.preventDefault();void save();}}>
            <label>Тип зв’язку<select value={draft.kind} onChange={event=>setDraft({...draft,kind:event.target.value as Kind})}>
              {Object.entries(kinds).map(([value,label])=><option key={value} value={value}>{label}</option>)}
            </select></label>
            <label>Рішення<select value={draft.status} onChange={event=>setDraft({...draft,status:event.target.value as Decision,content_checked:false})}>
              <option value="candidate">Залишити на перевірці</option>
              <option value="verified">Підтвердити для навчання</option>
              <option value="excluded">Відхилити зв’язок</option>
            </select></label>
            <label>Змістове обґрунтування<textarea required minLength={12} maxLength={1500} value={draft.rationale}
              onChange={event=>setDraft({...draft,rationale:event.target.value})}/></label>
            {draft.status==='verified'&&<label className="review-mapping-attest">
              <input type="checkbox" checked={draft.content_checked}
                onChange={e=>setDraft({...draft,content_checked:e.target.checked})}/>
              <span>Звірено запитання, усі варіанти, ілюстрації та нормативний текст. Правило пояснює правильну відповідь.</span>
            </label>}
            <button className="button primary" disabled={busy||!account.recent_confirmation||
              draft.rationale.trim().length<12||(draft.status==='verified'&&!draft.content_checked)}>Зберегти відповідність</button>
          </form>
          {!account.recent_confirmation&&<AdminConfirmation account={account} onConfirmed={onAccount}/>}
        </section>}
      </div>:!error&&<p className="admin-empty">Завантажуємо запитання…</p>}
    </>}
    {error&&<Notice>{error}</Notice>}{notice&&<p role="status">{notice}</p>}
  </section>;
}
