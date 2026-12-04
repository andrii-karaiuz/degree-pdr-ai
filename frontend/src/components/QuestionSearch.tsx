import { ArrowLeft, Bookmark, Check, ChevronLeft, ChevronRight, Search, X } from 'lucide-react';
import { useEffect,useState } from 'react';
import { safeImageUrl,searchQuestions } from '../api';
import type { CategoryCode, QuestionFilter, SearchMaterial, SearchPage, SearchSpec, TestSize } from '../types';
import { Loading,Notice } from './Shared';
import { questionCount } from './TestSettings';
export interface SearchState {query:string;match:SearchSpec['match'];sort:SearchSpec['sort'];filter:QuestionFilter;page:number;size:TestSize;material?:SearchMaterial}
export function QuestionSearch({categories,state,onChange,onBack,onChooseCategories,onStart,starting,error,revision=0,admin=false,provider=searchQuestions}:{categories:CategoryCode[];state:SearchState;onChange:(patch:Partial<SearchState>)=>void;onBack:()=>void;onChooseCategories:()=>void;onStart:(spec:SearchSpec,filter:QuestionFilter,size:TestSize,total:number)=>void;starting:boolean;error:string;revision?:number;admin?:boolean;provider?:typeof searchQuestions}){
 const [data,setData]=useState<SearchPage|null>(null);const [loading,setLoading]=useState(true);const [failure,setFailure]=useState('');const [retry,setRetry]=useState(0);
 const material=admin?state.material??'all':'all';
 const searchSpec:SearchSpec={query:state.query,match:'words',sort:'relevance',...(material!=='all'?{material}:{})};
 useEffect(()=>{
  const controller=new AbortController();setLoading(true);setFailure('');setData(null);
  if(!categories.length){setLoading(false);setData(null);return()=>controller.abort();}
  const timer=setTimeout(()=>{void provider(searchSpec,state.filter,categories,state.page,controller.signal)
   .then(result=>{if(!controller.signal.aborted){if(state.page>Math.max(1,result.total_pages))onChange({page:Math.max(1,result.total_pages)});else setData(result);}}).catch(e=>{if(!controller.signal.aborted)setFailure((e as Error).message);}).finally(()=>{if(!controller.signal.aborted)setLoading(false);});},300);
  return()=>{clearTimeout(timer);controller.abort();};
 },[state.query,state.filter,state.page,categories,revision,retry,material,provider]);
 const spec=searchSpec;const maximum=data?.total||0;
 function train(focusId?:number){if(!categories.length){onChooseCategories();return;}onStart({...spec,focusId},state.filter,focusId?1:state.size,focusId?1:maximum);}
 return <section className="question-search-screen" data-screen="search"><button className="back-link" onClick={onBack}><ArrowLeft size={17}/> Назад</button><h1>Пошук запитань</h1>
  <p className="search-description">Знайдіть потрібне запитання за ключовими словами або номером.</p>
  {!categories.length&&<p className="search-scope-note">Для пошуку та тренування виберіть категорії в <button className="text-button" onClick={onChooseCategories}>Кабінет → Категорії</button>.</p>}
  <label className="search-field"><Search size={19}/><input aria-label="Пошук запитань" placeholder="Текст або номер запитання" value={state.query} maxLength={200} onChange={e=>onChange({query:e.target.value,page:1})}/>{state.query&&<button aria-label="Очистити пошук" className="search-clear" onClick={()=>onChange({query:'',page:1})}><X size={18}/></button>}</label>
  <label className="search-filter-field">Фільтр<select aria-label="Фільтр пошуку" value={state.filter} onChange={e=>onChange({filter:e.target.value as QuestionFilter,page:1})}><option value="all">Усі</option><option value="new">Нові</option><option value="mistakes">Мої помилки</option><option value="correct">Правильно пройдені</option><option value="saved">Закладки</option></select></label>
  {admin&&<label className="search-filter-field">Матеріали пояснення<select aria-label="Матеріали пояснення" value={material}
    onChange={e=>onChange({material:e.target.value as SearchMaterial,page:1})}>
    <option value="all">Усі запитання</option><option value="rules">З посиланням на ПДР</option>
    <option value="school_note">З коментарем автошколи</option><option value="video">З посиланням на відео</option>
  </select></label>}

  {loading?<Loading text="Шукаємо запитання…"/>:failure?<Notice retry={()=>setRetry(n=>n+1)}>{failure}</Notice>:data&&<>
   <p className="search-count" role="status">Знайдено запитань: <strong>{data.total.toLocaleString('uk-UA')}</strong></p>
   {data.excluded_by&&<p className="search-scope-note" role="status">{data.excluded_by==='category'?`Запитання ${data.exact_identifier} не належить до обраних категорій. Для пошуку цього запитання змініть вибір у «Кабінет → Категорії».`:data.excluded_by==='material'?`Запитання ${data.exact_identifier} не відповідає вибраним фільтрам.`:`Запитання ${data.exact_identifier} виключено поточним фільтром історії. Щоб його знайти, оберіть фільтр «Усі».`}</p>}
   {!!maximum&&<div className="search-train-panel"><button className="button primary full" onClick={()=>train()} disabled={starting}>{starting?'ГОТУЄМО ТЕСТ…':'ТРЕНУВАТИ ДОБІРКУ'}</button><details className="search-quantity-settings"><summary>Кількість запитань: <strong>{questionCount(state.size,maximum)} із {maximum}</strong></summary><label className="visually-hidden" htmlFor="search-quantity">Кількість запитань у добірці</label><input id="search-quantity" type="range" min="1" max={maximum} value={questionCount(state.size,maximum)} onChange={e=>onChange({size:Number(e.target.value)})} disabled={starting}/><div className="quantity-presets">{([10,20,'all'] as const).map(n=><button key={n} aria-pressed={state.size===n} onClick={()=>onChange({size:n})} disabled={starting}>{n==='all'?'Усі':n}</button>)}</div></details></div>}
   {!data.items.length?(!data.excluded_by&&<p className="empty-state">{data.exact_identifier?'Запитання з таким повним номером відсутнє в навчальному банку.':'За цим запитом і фільтрами нічого не знайдено.'}</p>):<div className="search-result-list">{data.items.map(item=><button className="search-result-row" aria-labelledby={`search-number-${item.id} search-text-${item.id}`} key={item.id} onClick={()=>train(item.id)} disabled={starting}>
    <span id={`search-number-${item.id}`} className="search-result-number">Запитання {item.source_key}</span><strong id={`search-text-${item.id}`}>{item.excerpt}{item.excerpt.length===260?'…':''}</strong>{item.image&&safeImageUrl(item.image.url)&&<img className="search-result-thumbnail" src={safeImageUrl(item.image.url)} alt={`Зображення запитання ${item.source_key}`} loading="lazy"/>}<span>{item.topic_code}. {item.topic_title}</span><small>{item.attempt_count===0?'Ще не пройдено':item.latest_correct?<><Check size={14}/> Остання відповідь правильна</>:<><X size={14}/> Остання відповідь неправильна</>}{item.mistake_count>0&&` · Помилок: ${item.mistake_count}`}{item.bookmarked&&<><Bookmark size={13}/> Збережено</>}</small>{item.matched_in_options&&<small>Є збіг у варіантах відповідей</small>}
   </button>)}</div>}
   {data.total_pages>1&&<div className="collection-pagination"><button className="button secondary" onClick={()=>onChange({page:state.page-1})} disabled={state.page<=1||starting}><ChevronLeft size={17}/> Назад</button><span>{state.page} / {data.total_pages}</span><button className="button secondary" onClick={()=>onChange({page:state.page+1})} disabled={state.page>=data.total_pages||starting}>Далі <ChevronRight size={17}/></button></div>}
  </>}{error&&<Notice>{error}</Notice>}
 </section>;
}
