import { useEffect, useRef, useState } from 'react';
import { ArrowLeft, ArrowRight, BookOpen, ExternalLink, Play, Search } from 'lucide-react';
import { personal, request } from '../api';
import { Loading, Notice } from './Shared';
import { TheoryBlocks } from './TheoryBlocks';
import { LectureStudy } from './LectureStudy';
import { duration, ruleLink, videoLink } from '../theory';
import type { Lecture, ReadingState, RuleRevision, RuleSearch, RuleSection, SectionDocument } from '../theory';

const route=()=>location.hash.startsWith('#theory')?location.hash:'#theory';
export function TheoryPage(){
  const [path,setPath]=useState(route);const [catalogue,setCatalogue]=useState<{revision:RuleRevision;sections:RuleSection[]}|null>(null);
  const [state,setState]=useState<ReadingState|null>(null);const [videos,setVideos]=useState<Lecture[]>([]);
  const [document,setDocument]=useState<SectionDocument|null>(null);const [video,setVideo]=useState<Lecture|null>(null);
  const [loading,setLoading]=useState(true);const [detailLoading,setDetailLoading]=useState(false);const [error,setError]=useState('');
  const [query,setQuery]=useState('');const [results,setResults]=useState<RuleSearch|null>(null);const [searchPage,setSearchPage]=useState(1);const [searching,setSearching]=useState(false);
  const [revision,setRevision]=useState(0);const [writing,setWriting]=useState<number|null>(null);
  const [fontPending,setFontPending]=useState(false);
  const [videoRequest,setVideoRequest]=useState(0),[validatedSeek,setValidatedSeek]=useState(0);
  const progressQueue=useRef(Promise.resolve());const lastPosition=useRef<number|null>(null);
  const parts=path.split('/');const sectionNo=parts[1]==='section'?Number(parts[2]):null;
  let locator:string|null=null;try{locator=parts[3]?decodeURIComponent(parts[3]):null;}catch{/* Invalid fragment remains unresolved. */}const videoId=parts[1]==='video'?Number(parts[2]):null;
  const start=videoId&&parts[3]?Number(parts[3]):0;const end=videoId&&parts[4]?Number(parts[4]):undefined;
  function navigate(next:string){history.pushState({},'',next);setPath(next);setError('');}
  useEffect(()=>{function changed(){setPath(route());}window.addEventListener('popstate',changed);window.addEventListener('hashchange',changed);return()=>{window.removeEventListener('popstate',changed);window.removeEventListener('hashchange',changed);};},[]);
  useEffect(()=>{
    const c=new AbortController();setLoading(true);setError('');
    Promise.all([request<{revision:RuleRevision;sections:RuleSection[]}>('/api/theory',{signal:c.signal}),personal<ReadingState>('/api/theory/state',{signal:c.signal}),request<Lecture[]>('/api/theory/videos',{signal:c.signal})])
      .then(([catalogue,state,videos])=>{if(!c.signal.aborted){setCatalogue(catalogue);setState(state);setVideos(videos);}})
      .catch(e=>{if(!c.signal.aborted)setError(e.message);}).finally(()=>{if(!c.signal.aborted)setLoading(false);});return()=>c.abort();
  },[revision]);
  useEffect(()=>{
    const c=new AbortController();const sameVideo=video?.id===videoId;setDocument(null);if(!sameVideo)setVideo(null);setDetailLoading(false);setError('');
    if(sectionNo){setDetailLoading(true);request<SectionDocument>(`/api/theory/sections/${sectionNo}`,{signal:c.signal}).then(d=>{if(!c.signal.aborted)setDocument(d);}).catch(e=>{if(!c.signal.aborted)setError(e.message);}).finally(()=>{if(!c.signal.aborted)setDetailLoading(false);});}
    else if(videoId){if(!sameVideo)setDetailLoading(true);request<Lecture>(`/api/theory/videos/${videoId}?start=${start}${end!==undefined?`&end=${end}`:''}`,{signal:c.signal}).then(v=>{if(!c.signal.aborted){setVideo(v);setValidatedSeek(n=>n+1);}}).catch(e=>{if(!c.signal.aborted)setError(e.message);}).finally(()=>{if(!c.signal.aborted)setDetailLoading(false);});}
    return()=>c.abort();
  },[sectionNo,videoId,start,end,revision,videoRequest]);
  useEffect(()=>{window.scrollTo({top:0,behavior:'auto'});},[sectionNo,videoId]);
  useEffect(()=>{
    if(loading||detailLoading)return;
    const heading=window.document.querySelector<HTMLElement>('#main-content h1');
    heading?.setAttribute('tabindex','-1');heading?.focus({preventScroll:true});
  },[path,loading,detailLoading,document?.section.number,video?.id]);
  useEffect(()=>{
    if(!document||document.section.number!==sectionNo)return;
    const wanted=locator?document.section.blocks.find(b=>b.locator===locator||b.number===locator):null;
    const timer=setTimeout(()=>{if(wanted)window.document.getElementById(`rule-${wanted.locator}`)?.scrollIntoView({block:'start'});},40);
    return()=>clearTimeout(timer);
  },[document,locator,sectionNo]);
  useEffect(()=>{
    if(!document)return;
    let timer:ReturnType<typeof setTimeout>|undefined;let ready=false;let pendingId:number|null=null;
    const record=(id:number)=>{
      if(lastPosition.current===id)return;lastPosition.current=id;
      progressQueue.current=progressQueue.current.catch(()=>{}).then(()=>personal('/api/theory/progress',{method:'PUT',keepalive:true,body:JSON.stringify({block_id:id})})).then(()=>{const block=document.section.blocks.find(b=>b.id===id);if(block)setState(s=>s&&({...s,progress:{block_id:id,locator:block.locator,section_number:document.section.number}}));}).catch(e=>{lastPosition.current=null;setError(e.message);});
    };
    const gate=setTimeout(()=>{ready=true;},500);
    const observer=new IntersectionObserver(entries=>{
      if(!ready)return;
      const visible=entries.filter(e=>e.isIntersecting).sort((a,b)=>a.boundingClientRect.top-b.boundingClientRect.top);
      if(!visible.length)return;const id=Number((visible[0].target as HTMLElement).dataset.blockId);
      if(lastPosition.current===id)return;
      pendingId=id;clearTimeout(timer);timer=setTimeout(()=>record(id),650);
    },{rootMargin:'-100px 0px -55% 0px',threshold:0});
    const registration=setTimeout(()=>{window.document.querySelectorAll('[data-block-id]').forEach(el=>observer.observe(el));},550);
    const flush=()=>{if(pendingId!==null)record(pendingId);};window.addEventListener('pagehide',flush);
    return()=>{flush();window.removeEventListener('pagehide',flush);clearTimeout(timer);clearTimeout(gate);clearTimeout(registration);observer.disconnect();};
  },[document]);
  useEffect(()=>{
    const c=new AbortController();setResults(null);if(!query.trim()){setSearching(false);return;}
    setSearching(true);const timer=setTimeout(()=>{request<RuleSearch>(`/api/theory/search?q=${encodeURIComponent(query.trim())}&page=${searchPage}`,{signal:c.signal}).then(r=>{if(!c.signal.aborted)setResults(r);}).catch(e=>{if(!c.signal.aborted)setError(e.message);}).finally(()=>{if(!c.signal.aborted)setSearching(false);});},300);
    return()=>{clearTimeout(timer);c.abort();};
  },[query,searchPage]);
  async function bookmark(id:number){if(writing!==null)return;setWriting(id);setError('');const saved=state?.bookmarks.some(b=>b.id===id);
    try{await personal(`/api/theory/bookmarks/${id}`,{method:saved?'DELETE':'PUT'});setState(await personal<ReadingState>('/api/theory/state'));}catch(e){setError((e as Error).message);}finally{setWriting(null);}}
  async function font(size:number){if(fontPending)return;setFontPending(true);try{await personal('/api/theory/font',{method:'PUT',body:JSON.stringify({font_size:size})});setState(s=>s&&({...s,font_size:size}));}catch(e){setError((e as Error).message);}finally{setFontPending(false);}}
  const back=(to='#theory')=><button className="back-link" onClick={()=>navigate(to)}><ArrowLeft size={17}/> Назад</button>;
  const lectureLinks=(list:Lecture[])=><div className="theory-video-list">{list.map(v=><button className="theory-video-row" key={v.id} onClick={()=>navigate(`#theory/video/${v.id}`)}><img loading="lazy" src={v.thumbnail_url} alt={`Обкладинка: ${v.title}`}/><span><strong>{v.title}</strong><small>{duration(v.duration_seconds)}</small><small>{v.mappings.length?`Розділи: ${v.mappings.map(m=>m.group_code||m.section_number).join(', ')} · за назвою відео`:'Прив’язка до розділів потребує уточнення'}</small></span><Play size={20}/></button>)}</div>;
  if(loading)return <Loading text="Завантажуємо теорію…"/>;
  if(!catalogue||!state)return <section data-screen="theory-error"><Notice retry={()=>setRevision(n=>n+1)}>{error||'Теорія недоступна'}</Notice></section>;
  const header=<p className="theory-source">Редакція ПДР від {catalogue.revision.edition_date} · <a href={catalogue.revision.source_url} target="_blank" rel="noreferrer">Верховна Рада України <ExternalLink size={12}/></a></p>;
  if(detailLoading)return <section data-screen="theory-loading">{back()}<Loading text="Завантажуємо…"/></section>;
  if(sectionNo&&document){const section=document.section;
    const attachments:Record<number,string>={8:'12/f89740n1279.doc',30:'141/f89740n2526.docx',33:'141/f89740n2524.docx',34:'141/f89740n2525.docx'};
    const anchorMatches=locator?section.blocks.filter(b=>b.locator===locator||b.number===locator):[];
    return <section className="theory-reader" data-screen="theory-section">{back('#theory/read')}<h1>{section.number}. {section.title}</h1>{header}
      <div className="theory-reader-tools"><label>Шрифт <select aria-label="Розмір шрифту" value={state.font_size} disabled={fontPending} onChange={e=>void font(Number(e.target.value))}>{[14,16,18,20,22,24,26,28].map(n=><option key={n} value={n}>{n} px</option>)}</select></label><a href={ruleLink(section.number,section.blocks[0]?.locator||'')}>На початок розділу</a></div>
      {!!section.groups.length&&<nav className="theory-groups" aria-label="Групи розділу">{section.groups.map(g=><a key={g.code} href={ruleLink(section.number,section.blocks.find(b=>b.kind==='group'&&b.group_code===g.code)!.locator)}>{g.code} {g.title}</a>)}</nav>}
      {attachments[section.number]&&catalogue.revision.edition_date==='2026-10-14'&&<p className="theory-muted">Графічні зображення: <a href={`https://zakon.rada.gov.ua/laws/file/text/${attachments[section.number]}`} target="_blank" rel="noreferrer">офіційний додаток із сайту Верховної Ради</a>.</p>}
      {locator&&anchorMatches.length!==1&&<Notice>Пункт за цим посиланням не вдалося однозначно знайти в поточній редакції. Відкрито повний розділ.</Notice>}
      {error&&<Notice>{error}</Notice>}
      <TheoryBlocks blocks={section.blocks} sectionNumber={section.number} fontSize={state.font_size} bookmarks={state.bookmarks} writing={writing} onBookmark={id=>void bookmark(id)}/>
      <div className="theory-section-navigation"><button className="button secondary" disabled={section.number===1} onClick={()=>navigate(`#theory/section/${section.number-1}`)}><ArrowLeft size={16}/> Попередній розділ</button><button className="button secondary" disabled={section.number===34} onClick={()=>navigate(`#theory/section/${section.number+1}`)}>Наступний розділ <ArrowRight size={16}/></button></div>
      {!!section.videos.length&&<><h2>Відео до розділу</h2>{lectureLinks(section.videos)}</>}</section>;
  }
  if(videoId&&video&&video.id===videoId)return <section className="lecture-page" data-screen="theory-video">{back('#theory/videos')}<h1>{video.title}</h1><LectureStudy key={video.id} video={video} fontSize={state.font_size} seekVersion={validatedSeek} onSeek={(at,to)=>{setVideoRequest(n=>n+1);navigate(videoLink(video.id,at,to));}}/>{error&&<Notice>{error}</Notice>}</section>;
  if(parts[1]==='videos')return <section data-screen="theory-videos">{back()}<h1>Відеолекції ПДР</h1><p className="lead">Навчальні відео Корпорації Автошкіл · {videos.length} лекцій</p>{lectureLinks(videos)}</section>;
  if(parts[1]==='read')return <section data-screen="theory-read">{back()}<h1>Читати ПДР</h1>{header}{error&&<Notice>{error}</Notice>}
      {state.progress&&<button className="button secondary" onClick={()=>navigate(ruleLink(state.progress!.section_number,state.progress!.locator))}>Продовжити читання · розділ {state.progress.section_number}</button>}
      <label className="search-field"><Search size={18}/><input aria-label="Пошук у ПДР" placeholder="Текст або номер пункту, наприклад 12.4" value={query} onChange={e=>{setQuery(e.target.value);setSearchPage(1);}}/></label>
      {query.trim()?searching?<Loading text="Шукаємо у ПДР…"/>:results&&<div className="theory-search"><p>Знайдено: {results.total}</p>{results.items.map(b=><button className="theory-search-row" key={b.id} onClick={()=>navigate(ruleLink(b.section_number,b.locator))}><strong>Розділ {b.section_number} · {b.number||'Абзац'}</strong><span>{b.excerpt}</span></button>)}<div className="theory-section-navigation"><button disabled={searchPage===1} onClick={()=>setSearchPage(n=>n-1)}>Назад</button><span>Сторінка {searchPage}</span><button disabled={results.total<=searchPage*results.page_size} onClick={()=>setSearchPage(n=>n+1)}>Далі</button></div></div>:<>
      <details className="theory-bookmarks"><summary>Збережені пункти · {state.bookmarks.length}</summary>{state.bookmarks.map(b=><button className="theory-search-row" key={b.id} onClick={()=>navigate(ruleLink(b.section_number,b.locator))}><strong>{b.section_number}. {b.section_title}</strong><span>{b.excerpt}</span></button>)}</details>
      <div className="theory-section-list">{catalogue.sections.map(s=><button className="theory-section-row" key={s.id} onClick={()=>navigate(`#theory/section/${s.number}`)}><span>{s.number}.</span><strong>{s.title}</strong><ArrowRight size={17}/></button>)}</div></>}
    </section>;
  if(sectionNo||videoId)return <section>{back()}<Notice retry={()=>setRevision(n=>n+1)}>{error||'Сторінку не знайдено'}</Notice></section>;
  return <section data-screen="theory-home"><h1>Теорія</h1><div className="format-list"><button className="theory-home-row" onClick={()=>navigate('#theory/read')}><BookOpen/><span><strong>Читати ПДР</strong><small>34 розділи</small></span><ArrowRight/></button><button className="theory-home-row" onClick={()=>navigate('#theory/videos')}><Play/><span><strong>Відеолекції ПДР</strong><small>{videos.length} лекцій</small></span><ArrowRight/></button></div>{header}</section>;
}
