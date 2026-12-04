import { useEffect, useRef, useState } from 'react';
import { ChevronRight } from 'lucide-react';
import { request } from '../api';
import { duration } from '../theory';
import { lectureSectionNumbers, lectureTopicsFromSections } from '../lectureTopics';
import type { Lecture, LectureTheoryTopic, SectionDocument } from '../theory';
import { TheoryBlocks } from './TheoryBlocks';
import { YouTubePlayer } from './YouTubePlayer';
import { Loading, Notice } from './Shared';

export function LectureStudy({video,fontSize,onSeek,seekVersion=0,trackStudy=false}:{video:Lecture;fontSize:number;onSeek:(start:number,end?:number|null)=>void;seekVersion?:number;trackStudy?:boolean}){
  const [documents,setDocuments]=useState<Record<number,SectionDocument>>({});
  const cache=useRef<Record<number,SectionDocument>>({});
  const pending=useRef(new Map<number,Promise<SectionDocument>>());
  const [errors,setErrors]=useState<Record<number,string>>({});
  const [compatibleTopics,setCompatibleTopics]=useState<LectureTheoryTopic[]|null>(null);
  const [topicError,setTopicError]=useState(''),[retry,setRetry]=useState(0);
  const [compact,setCompact]=useState(false);
  const anchor=useRef<HTMLDivElement>(null),compactRef=useRef(false);
  async function load(number:number,force=false):Promise<SectionDocument>{
    if(!force&&cache.current[number])return cache.current[number];
    const active=pending.current.get(number);if(active)return active;
    setErrors(e=>({...e,[number]:''}));
    const work=request<SectionDocument>(`/api/theory/sections/${number}`).then(doc=>{
      cache.current[number]=doc;setDocuments(d=>({...d,[number]:doc}));return doc;
    }).catch(e=>{setErrors(old=>({...old,[number]:(e as Error).message}));throw e;}).finally(()=>pending.current.delete(number));
    pending.current.set(number,work);return work;
  }
  useEffect(()=>{
    if(video.theory_topics!==undefined)return;
    let active=true;setTopicError('');
    void Promise.all(lectureSectionNumbers(video).map(n=>load(n))).then(()=>{
      if(active)setCompatibleTopics(lectureTopicsFromSections(video,cache.current));
    }).catch(e=>{if(active)setTopicError((e as Error).message);});
    return()=>{active=false;};
  },[video,retry]);
  useEffect(()=>{
    const mq=window.matchMedia?.('(min-width:900px) and (min-height:700px)');
    const update=(value:boolean)=>{compactRef.current=value;setCompact(value);};
    function scroll(){
      if(!mq?.matches){update(false);return;}
      const top=(anchor.current?.getBoundingClientRect().top??0)+window.scrollY;
      if(window.scrollY<=0||window.scrollY<top-80)update(false);
      else if(window.scrollY>top+8)update(true);
    }
    const resize=()=>{if(!mq?.matches)update(false);};
    window.addEventListener('scroll',scroll,{passive:true});mq?.addEventListener('change',resize);
    return()=>{window.removeEventListener('scroll',scroll);mq?.removeEventListener('change',resize);};
  },[]);
  function readScroll(top:number){
    if(top<=0||compactRef.current||!window.matchMedia?.('(min-width:900px) and (min-height:700px)').matches)return;
    compactRef.current=true;setCompact(true);
    const at=(anchor.current?.getBoundingClientRect().top??0)+window.scrollY;
    requestAnimationFrame(()=>window.scrollTo({top:at+9,behavior:'instant'}));
  }
  const topics=video.theory_topics??compatibleTopics??[];
  const ids=new Set(topics.flatMap(t=>t.block_ids));
  const unlinked=(video.segments??[]).filter(s=>!s.references.some(r=>
    r.block_id!==undefined?ids.has(r.block_id):documents[r.section_number]?.section.blocks.some(b=>b.locator===r.locator&&ids.has(b.id))));
  function topicBlock(topic:LectureTheoryTopic){
    const doc=documents[topic.section_number],blocks=doc?.section.blocks.filter(b=>topic.block_ids.includes(b.id));
    const valid=blocks?.length===topic.block_ids.length&&!!blocks.length;
    return <details className="lecture-topic" key={topic.id} onToggle={e=>{if(e.currentTarget.open)void load(topic.section_number).catch(()=>{});}}>
      <summary><ChevronRight size={19} aria-hidden="true"/><span>{topic.title}</span></summary>
      {topic.start_seconds!=null&&<button className="text-button lecture-topic-seek" onClick={()=>onSeek(topic.start_seconds!)}>Дивитися з {duration(topic.start_seconds)}</button>}
      {errors[topic.section_number]||doc&&!valid?<Notice retry={()=>void load(topic.section_number,true).catch(()=>{})}>{errors[topic.section_number]||'Не вдалося завантажити повний текст теми.'}</Notice>:valid?<TheoryBlocks blocks={blocks!} sectionNumber={topic.section_number} fontSize={fontSize} videoId={video.id} onSeek={onSeek}/>:<Loading text="Завантажуємо теорію…"/>}
    </details>;
  }
  return <><div className="lecture-scroll-anchor" ref={anchor} aria-hidden="true"/><div className={`lecture-study${compact?' is-compact':''}`}>
    <div className="lecture-player-dock">
      <YouTubePlayer key={video.id} video={video} start={video.start_seconds??0} end={video.end_seconds} seekVersion={seekVersion} trackStudy={trackStudy} reportIssue={trackStudy}/>
      {!!video.chapters?.length&&<label className="lecture-chapter-picker"><span className="sr-only">Момент лекції</span><select aria-label="Момент лекції" value="" onChange={e=>{if(e.target.value!=='')onSeek(Number(e.target.value));}}><option value="">Момент лекції</option>{video.chapters.map(c=><option key={c.id} value={c.start_seconds}>{duration(c.start_seconds)} · {c.title}</option>)}</select></label>}
    </div>
    <div className="lecture-reading" tabIndex={0} aria-label="Теорія до лекції" onScroll={e=>readScroll(e.currentTarget.scrollTop)}>
      {!!topics.length&&<><h2>Теорія до лекції</h2><div className="lecture-topics">{topics.map(topicBlock)}</div></>}
      {topicError?<Notice retry={()=>setRetry(n=>n+1)}>{topicError}</Notice>:video.theory_topics===undefined&&compatibleTopics===null&&<Loading text="Завантажуємо теми…"/>}
      {(video.theory_topics!==undefined||compatibleTopics!==null)&&!!unlinked.length&&<div className="lecture-unlinked"><h3>Інші відеофрагменти</h3><ul>{unlinked.map(s=><li key={s.id}><button className="text-button" onClick={()=>onSeek(s.start_seconds,s.end_seconds)}>Дивитися з {duration(s.start_seconds)}{s.title?` · ${s.title}`:''}</button></li>)}</ul></div>}
      {video.description?.trim()&&<details className="lecture-description"><summary>Опис заняття</summary><p className="theory-description">{video.description}</p></details>}
    </div>
  </div></>;
}
