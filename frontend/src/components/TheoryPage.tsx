import { useEffect, useRef, useState } from 'react';
import { ArrowLeft, ArrowRight, BookOpen, ExternalLink, Play, Search } from 'lucide-react';
import { ApiError, personal, request } from '../api';
import { Loading, Notice } from './Shared';
import { TheoryBlocks } from './TheoryBlocks';
import { LectureStudy } from './LectureStudy';
import { SignNavigation } from './SignNavigation';
import { SchoolAccessNotice } from './SchoolAccessNotice';
import { MenuChevron, MenuIcon } from './MenuIcons';
import { duration, ruleLink, videoLink } from '../theory';
import type { Lecture, ReadingState, RuleRevision, RuleSearch, RuleSection, SectionDocument } from '../theory';
import { useReadingTime } from '../hooks/useReadingTime';
import { ProLock, useProAccess } from './ProInterest';

type LocalTheory={
  sections:SectionDocument['section'][];reading:ReadingState;onReading:(state:ReadingState)=>Promise<void>;
  imageSource:(url:string)=>string|undefined;
};
export function TheoryPage({trackStudy=false,local}:{trackStudy?:boolean;local?:LocalTheory}={}){
  const prefix=local?'#offline':'';
  const ruleRoute=(section:number,locator:string)=>prefix?prefix+'/'+ruleLink(section,locator).slice(1):ruleLink(section,locator);
  const route=()=>{
    const hash=prefix?location.hash.replace(/^#offline\//,'#'):location.hash;
    return hash.startsWith('#theory')?hash:'#theory';
  };
  const pro=useProAccess();
  const [path,setPath]=useState(route);const [catalogue,setCatalogue]=useState<{revision:RuleRevision;sections:RuleSection[]}|null>(null);
  const [state,setState]=useState<ReadingState|null>(null);const [videos,setVideos]=useState<Lecture[]>([]);
  const [videosLocked,setVideosLocked]=useState(false);
  const [videoLocked,setVideoLocked]=useState(false);
  const [document,setDocument]=useState<SectionDocument|null>(null);const [video,setVideo]=useState<Lecture|null>(null);
  const [loading,setLoading]=useState(true);const [detailLoading,setDetailLoading]=useState(false);const [error,setError]=useState('');
  const [query,setQuery]=useState('');const [results,setResults]=useState<RuleSearch|null>(null);const [searchPage,setSearchPage]=useState(1);const [searching,setSearching]=useState(false);
  const [revision,setRevision]=useState(0);const [writing,setWriting]=useState<number|null>(null);
  const [fontPending,setFontPending]=useState(false);
  const localReading=useRef(local?.reading);
  localReading.current=local?.reading;
  const saveLocalReading=local?.onReading;
  const [videoRequest,setVideoRequest]=useState(0),[validatedSeek,setValidatedSeek]=useState(0);
  const progressQueue=useRef(Promise.resolve());const lastPosition=useRef<number|null>(null);
  const reader=useRef<HTMLElement>(null), readerTools=useRef<HTMLDivElement>(null);
  const sectionHeading=useRef<HTMLHeadingElement>(null);
  const [sectionStartRequest,setSectionStartRequest]=useState(0);
  const signJump=useRef<string|null>(null);
  const parts=path.split('/');const sectionNo=parts[1]==='section'?Number(parts[2]):null;
  const sectionId=trackStudy&&!loading&&!detailLoading&&document?.section.number===sectionNo?document.section.id:undefined;
  useReadingTime(reader,sectionId);
  let locator:string|null=null;try{locator=parts[3]?decodeURIComponent(parts[3]):null;}catch{/* Invalid fragment remains unresolved. */}const videoId=parts[1]==='video'?Number(parts[2]):null;
  const start=videoId&&parts[3]?Number(parts[3]):0;const end=videoId&&parts[4]?Number(parts[4]):undefined;
  const [reviewBlocks,setReviewBlocks]=useState<number[]>([]);
  useEffect(()=>{
    if(!trackStudy||!sectionNo)return;
    const controller=new AbortController();
    void personal<{blocks:number[]}>('/api/account/review/blocks',{signal:controller.signal}).then(result=>{
      if(!controller.signal.aborted)setReviewBlocks(result.blocks);
    }).catch(()=>{if(!controller.signal.aborted)setReviewBlocks([]);});
    return()=>controller.abort();
  },[trackStudy,sectionNo]);
  function navigate(next:string){
    const hash=prefix?prefix+next.replace(/^#/,'/'):next;
    history.pushState({},'',hash);setPath(next);setError('');
    if(local)window.dispatchEvent(new PopStateEvent('popstate'));
  }
  function scrollToRule(target:string,interactive=false) {
    const element=window.document.getElementById('rule-'+target);
    if(!element)return;
    if (interactive) {
      element.tabIndex=-1;
      element.focus({preventScroll:true});
    }
    const smooth=interactive&&!window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    element.scrollIntoView({block:'start',behavior:smooth?'smooth':'auto'});
  }
  function jumpToSign(target:string) {
    const next=ruleLink(33,target);
    if(next===path){scrollToRule(target,true);return;}
    signJump.current=target;
    navigate(next);
  }
  function jumpToSectionStart() {
    signJump.current=null;
    const next=`#theory/section/${sectionNo}`;
    if(path!==next)navigate(next);
    // A repeated click is a scroll request even when the route is unchanged.
    setSectionStartRequest(n=>n+1);
  }
  useEffect(()=>{function changed(){setPath(route());}window.addEventListener('popstate',changed);window.addEventListener('hashchange',changed);return()=>{window.removeEventListener('popstate',changed);window.removeEventListener('hashchange',changed);};},[]);
  useEffect(()=>{
    if(local){
      setCatalogue({revision:{id:0,edition_date:'',source_url:'',source_sha256:'',rights_note:'',publication_note:''},sections:local.sections});
      setState(local.reading);setLoading(false);
      return;
    }
    const c=new AbortController();setLoading(true);setError('');
    Promise.all([request<{revision:RuleRevision;sections:RuleSection[]}>('/api/theory',{signal:c.signal}),personal<ReadingState>('/api/theory/state',{signal:c.signal}),request<Lecture[]>('/api/theory/videos',{signal:c.signal}).catch(error=>{
      if(error.status===403)return null;
      throw error;
    })])
      .then(([catalogue,state,videos])=>{if(!c.signal.aborted){setCatalogue(catalogue);setState(state);setVideos(videos??[]);setVideosLocked(videos===null);}})
      .catch(e=>{if(!c.signal.aborted)setError(e.message);}).finally(()=>{if(!c.signal.aborted)setLoading(false);});return()=>c.abort();
  },[revision,local?.sections]);
  useEffect(()=>{if(local?.reading)setState(local.reading);},[local?.reading]);
  useEffect(()=>{
    const c=new AbortController();const sameVideo=video?.id===videoId;setDocument(null);if(!sameVideo)setVideo(null);setDetailLoading(false);setError('');setVideoLocked(false);
    if(local){
      const section=local.sections.find(section=>section.number===sectionNo);
      if(section)setDocument({section,revision:{id:0,edition_date:'',source_url:'',source_sha256:'',rights_note:'',publication_note:''}});
      return;
    }
    if(sectionNo){setDetailLoading(true);request<SectionDocument>(`/api/theory/sections/${sectionNo}`,{signal:c.signal}).then(d=>{if(!c.signal.aborted)setDocument(d);}).catch(e=>{if(!c.signal.aborted)setError(e.message);}).finally(()=>{if(!c.signal.aborted)setDetailLoading(false);});}
    else if(videoId){if(!sameVideo)setDetailLoading(true);request<Lecture>(`/api/theory/videos/${videoId}?start=${start}${end!==undefined?`&end=${end}`:''}`,{signal:c.signal}).then(v=>{if(!c.signal.aborted){setVideo(v);setValidatedSeek(n=>n+1);}}).catch(e=>{if(!c.signal.aborted){if(e instanceof ApiError&&e.schoolAccessRequired){setVideo(null);setVideoLocked(true);}else setError(e.message);}}).finally(()=>{if(!c.signal.aborted)setDetailLoading(false);});}
    return()=>c.abort();
  },[sectionNo,videoId,start,end,revision,videoRequest,local?.sections]);
  useEffect(()=>{window.scrollTo({top:0,behavior:'auto'});},[sectionNo,videoId]);
  useEffect(()=>{
    if(loading||detailLoading||(signJump.current!==null&&signJump.current===locator))return;
    const heading=window.document.querySelector<HTMLElement>('#main-content h1');
    heading?.setAttribute('tabindex','-1');heading?.focus({preventScroll:true});
  },[path,locator,loading,detailLoading,document?.section.number,video?.id]);
  useEffect(()=>{
    if(!document||document.section.number!==sectionNo)return;
    const wanted=locator?document.section.blocks.find(b=>b.locator===locator||b.number===locator):null;
    if (loading||detailLoading)return;
    const frame=requestAnimationFrame(()=>{
      if(!locator){
        sectionHeading.current?.focus({preventScroll:true});
        sectionHeading.current?.scrollIntoView({block:'start',behavior:'auto'});
        return;
      }
      if(!wanted)return;
      const interactive=signJump.current===wanted.locator;
      signJump.current=null;
      scrollToRule(wanted.locator,interactive);
    });
    return()=>cancelAnimationFrame(frame);
  },[document,locator,sectionNo,loading,detailLoading,sectionStartRequest]);
  useEffect(()=>{
    if(!document)return;
    let timer:ReturnType<typeof setTimeout>|undefined;let ready=false;let pendingId:number|null=null;
    const record=(id:number)=>{
      if(lastPosition.current===id)return;lastPosition.current=id;
      progressQueue.current=progressQueue.current.catch(()=>{}).then(async()=>{
        const block=document.section.blocks.find(b=>b.id===id);if(!block)return;
        const progress={block_id:id,locator:block.locator,section_number:document.section.number};
        if(saveLocalReading&&localReading.current){await saveLocalReading({...localReading.current,progress});return;}
        await personal('/api/theory/progress',{method:'PUT',keepalive:true,body:JSON.stringify({block_id:id})});
        setState(s=>s&&({...s,progress}));
      }).catch(e=>{lastPosition.current=null;setError(e.message);});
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
    if(local){
      const needle=query.trim().toLocaleLowerCase('uk');
      const matches=local.sections.flatMap(section=>section.blocks.filter(block=>
        (block.number??'').includes(needle)||block.body.toLocaleLowerCase('uk').includes(needle)).map(block=>({
          id:block.id,locator:block.locator,number:block.number,excerpt:block.body.slice(0,220),
          section_number:section.number,section_title:section.title,
        })));
      const pageSize=15;
      setResults({items:matches.slice((searchPage-1)*pageSize,searchPage*pageSize),total:matches.length,page:searchPage,page_size:pageSize});
      setSearching(false);return;
    }
    setSearching(true);const timer=setTimeout(()=>{request<RuleSearch>(`/api/theory/search?q=${encodeURIComponent(query.trim())}&page=${searchPage}`,{signal:c.signal}).then(r=>{if(!c.signal.aborted)setResults(r);}).catch(e=>{if(!c.signal.aborted)setError(e.message);}).finally(()=>{if(!c.signal.aborted)setSearching(false);});},300);
    return()=>{clearTimeout(timer);c.abort();};
  },[query,searchPage,local?.sections]);
  async function bookmark(id:number){if(writing!==null)return;setWriting(id);setError('');const saved=state?.bookmarks.some(b=>b.id===id);
    try{
      if(local&&state&&document){
        const section=document.section, block=section.blocks.find(b=>b.id===id);
        if(!block)return;
        const bookmarks=saved?state.bookmarks.filter(b=>b.id!==id):[...state.bookmarks,
          {id,locator:block.locator,number:block.number,excerpt:block.body.slice(0,140),section_number:section.number,section_title:section.title}];
        await local.onReading({...state,bookmarks});
      }else{await personal(`/api/theory/bookmarks/${id}`,{method:saved?'DELETE':'PUT'});setState(await personal<ReadingState>('/api/theory/state'));}
    }catch(e){setError((e as Error).message);}finally{setWriting(null);}}
  async function font(size:number){if(fontPending)return;setFontPending(true);try{
    if(local&&state)await local.onReading({...state,font_size:size});
    else{await personal('/api/theory/font',{method:'PUT',body:JSON.stringify({font_size:size})});setState(s=>s&&({...s,font_size:size}));}
  }catch(e){setError((e as Error).message);}finally{setFontPending(false);}}
  const back=(to='#theory')=><button className="back-link" onClick={()=>navigate(to)}><ArrowLeft size={17}/> Назад</button>;
  const lectureLinks=(list:Lecture[])=><div className="theory-video-list">{list.map(v=><button className="theory-video-row" key={v.id} onClick={()=>navigate(`#theory/video/${v.id}`)}><img loading="lazy" src={v.thumbnail_url} alt={`Обкладинка: ${v.title}`}/><span><strong>{v.title}</strong><small>{duration(v.duration_seconds)}</small><small>{v.mappings.length?`Розділи: ${v.mappings.map(m=>m.group_code||m.section_number).join(', ')} · за назвою відео`:'Прив’язка до розділів потребує уточнення'}</small></span><Play size={20}/></button>)}</div>;
  if(loading)return <Loading text="Завантажуємо теорію…"/>;
  if(!catalogue||!state)return <section data-screen="theory-error"><Notice retry={()=>setRevision(n=>n+1)}>{error||'Теорія недоступна'}</Notice></section>;
  const header=local?<p className="theory-source">Завантажена редакція ПДР</p>:<p className="theory-source">Редакція ПДР від {catalogue.revision.edition_date} · <a href={catalogue.revision.source_url} target="_blank" rel="noreferrer">Верховна Рада України <ExternalLink size={12}/></a></p>;
  if(detailLoading)return <section data-screen="theory-loading">{back()}<Loading text="Завантажуємо…"/></section>;
  if(sectionNo&&document){const section=document.section;
    const attachments:Record<number,string>={8:'12/f89740n1279.doc',30:'141/f89740n2526.docx',33:'141/f89740n2524.docx',34:'141/f89740n2525.docx'};
    const anchorMatches=locator?section.blocks.filter(b=>b.locator===locator||b.number===locator):[];
    const signs=section.number===33;
    const content=<>
      {!signs&&!!section.groups.length&&<nav className="theory-groups" aria-label="Групи розділу">{section.groups.map(g=><a key={g.code} href={ruleRoute(section.number,section.blocks.find(b=>b.kind==='group'&&b.group_code===g.code)!.locator)}>{g.code} {g.title}</a>)}</nav>}
      {attachments[section.number]&&catalogue.revision.edition_date==='2026-10-14'&&<p className="theory-muted">Графічні зображення: <a href={`https://zakon.rada.gov.ua/laws/file/text/${attachments[section.number]}`} target="_blank" rel="noreferrer">офіційний додаток із сайту Верховної Ради</a>.</p>}
      {locator&&anchorMatches.length!==1&&<Notice>Пункт за цим посиланням не вдалося однозначно знайти в поточній редакції. Відкрито повний розділ.</Notice>}
      {error&&<Notice>{error}</Notice>}
      <TheoryBlocks blocks={section.blocks} sectionNumber={section.number} fontSize={state.font_size} bookmarks={state.bookmarks} writing={writing} reportIssues={trackStudy} imageSource={local?.imageSource}
        onBookmark={id=>void bookmark(id)} reviewBlocks={trackStudy?reviewBlocks:undefined}
        onReview={id=>void personal('/api/theory/progress',{method:'PUT',body:JSON.stringify({block_id:id})})
          .then(()=>{location.hash='tests/review/section/'+document.section.number;}).catch(e=>setError(e.message))}/>
      <div className="theory-section-navigation"><button className="button secondary" disabled={section.number===1} onClick={()=>navigate(`#theory/section/${section.number-1}`)}><ArrowLeft size={16}/> Попередній розділ</button><button className="button secondary" disabled={section.number===34} onClick={()=>navigate(`#theory/section/${section.number+1}`)}>Наступний розділ <ArrowRight size={16}/></button></div>
      {!!section.videos.length&&<><h2>Відео до розділу</h2>{lectureLinks(section.videos)}</>}
    </>;
    return <section ref={reader} className={`theory-reader${signs?' theory-signs':''}`} data-screen="theory-section">
      {back('#theory/read')}<h1 ref={sectionHeading} tabIndex={-1}>{section.number}. {section.title}</h1>{header}
      <div ref={readerTools} className="theory-reader-tools"><label>Шрифт <select aria-label="Розмір шрифту" value={state.font_size} disabled={fontPending} onChange={e=>void font(Number(e.target.value))}>{[14,16,18,20,22,24,26,28].map(n=><option key={n} value={n}>{n} px</option>)}</select></label><a href={`${prefix?prefix+'/':'#'}theory/section/${section.number}`} onClick={event=>{
        if(event.button||event.metaKey||event.ctrlKey||event.shiftKey||event.altKey)return;
        event.preventDefault();jumpToSectionStart();
      }}>На початок розділу</a></div>
      {signs?<div className="sign-reader-grid">
        <SignNavigation section={section} reader={reader} toolbar={readerTools} onJump={jumpToSign}/>
        <div className="sign-reader-content">{content}</div>
      </div>:content}
    </section>;
  }
  if(videoId&&video&&video.id===videoId)return <section className="lecture-page" data-screen="theory-video">{back('#theory/videos')}<h1>{video.title}</h1><LectureStudy key={video.id} video={video} fontSize={state.font_size} seekVersion={validatedSeek} trackStudy={trackStudy} onSeek={(at,to)=>{setVideoRequest(n=>n+1);navigate(videoLink(video.id,at,to));}}/>{error&&<Notice>{error}</Notice>}</section>;
  if(videoId&&(pro.locked||videoLocked))return <section>{back('#theory/videos')}<h1>Відеолекція ПДР</h1><SchoolAccessNotice feature="video" source="video_link"/></section>;
  if(parts[1]==='videos'||local&&videoId)return <section data-screen="theory-videos">{back()}<h1>Відеолекції ПДР</h1>{local?<Notice>Для відеолекцій потрібне підключення до сервера й YouTube.</Notice>:pro.locked||videosLocked?<SchoolAccessNotice feature="video" source="video_link"/>:lectureLinks(videos)}</section>;
  if(parts[1]==='read')return <section data-screen="theory-read">{back()}<h1>Читати ПДР</h1>{header}{error&&<Notice>{error}</Notice>}
      {state.progress&&<button className="button secondary" onClick={()=>navigate(ruleLink(state.progress!.section_number,state.progress!.locator))}>Продовжити читання · розділ {state.progress.section_number}</button>}
      <label className="search-field"><Search size={18}/><input aria-label="Пошук у ПДР" placeholder="Текст або номер пункту, наприклад 12.4" value={query} onChange={e=>{setQuery(e.target.value);setSearchPage(1);}}/></label>
      {query.trim()?searching?<Loading text="Шукаємо у ПДР…"/>:results&&<div className="theory-search"><p>Знайдено: {results.total}</p>{results.items.map(b=><button className="theory-search-row" key={b.id} onClick={()=>navigate(ruleLink(b.section_number,b.locator))}><strong>Розділ {b.section_number} · {b.number||'Абзац'}</strong><span>{b.excerpt}</span></button>)}<div className="theory-section-navigation"><button disabled={searchPage===1} onClick={()=>setSearchPage(n=>n-1)}>Назад</button><span>Сторінка {searchPage}</span><button disabled={results.total<=searchPage*results.page_size} onClick={()=>setSearchPage(n=>n+1)}>Далі</button></div></div>:<>
      <details className="theory-bookmarks"><summary>Збережені пункти · {state.bookmarks.length}</summary>{state.bookmarks.map(b=><button className="theory-search-row" key={b.id} onClick={()=>navigate(ruleLink(b.section_number,b.locator))}><strong>{b.section_number}. {b.section_title}</strong><span>{b.excerpt}</span></button>)}</details>
      <div className="theory-section-list">{catalogue.sections.map(s=><button className="theory-section-row" key={s.id} onClick={()=>navigate(`#theory/section/${s.number}`)}><span>{s.number}.</span><strong>{s.title}</strong><ArrowRight size={17}/></button>)}</div></>}
    </section>;
  if(sectionNo||videoId)return <section>{back()}<Notice retry={()=>setRevision(n=>n+1)}>{error||'Сторінку не знайдено'}</Notice></section>;
  return <section data-screen="theory-home"><h1>Теорія</h1><div className="format-list"><button className="theory-home-row" onClick={()=>navigate('#theory/read')}><MenuIcon icon={BookOpen} /><span><strong>Читати ПДР</strong><small>{catalogue.sections.length} розділи</small></span><MenuChevron /></button><button className="theory-home-row" aria-haspopup={!local&&pro.locked?'dialog':undefined} onClick={()=>!local&&pro.locked?pro.open('video','theory_home'):navigate('#theory/videos')}><MenuIcon icon={Play} /><span><strong>Відеолекції ПДР</strong><small>{local?'Доступні з мережею':pro.locked||videosLocked?'Доступ PRO':`${videos.length} лекцій`}</small></span>{!local&&pro.locked?<ProLock/>:<MenuChevron />}</button></div>{header}</section>;
}
