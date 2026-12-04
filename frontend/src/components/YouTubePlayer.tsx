import { useEffect, useRef, useState } from 'react';
import { ExternalLink } from 'lucide-react';
import { youtubeEmbed } from '../theory';
import type { Lecture } from '../theory';
import { reportVideoStart } from '../studyActivity';
import { ProblemReportButton } from './ProblemReport';

const origin='https://www.youtube-nocookie.com';
export function YouTubePlayer({video,start,end,seekVersion=0,trackStudy=false,reportIssue=false}:{video:Lecture;start:number;end?:number|null;seekVersion?:number;trackStudy?:boolean;reportIssue?:boolean}){
  const frame=useRef<HTMLIFrameElement>(null);
  // Changing a timestamp must not replace/reload the iframe or close theory.
  const [src]=useState(()=>youtubeEmbed(video.youtube_id,start,end));
  const [failed,setFailed]=useState(video.embedding_status==='blocked');
  const ready=useRef(false),playing=useRef(false),pending=useRef<number|null>(null);
  const boundary=useRef(end),last=useRef(`${start}:${end??''}:${seekVersion}`),awaiting=useRef<number|null>(null);
  const reportTime=useRef(start);
  function command(func:string,args:unknown[]=[]){frame.current?.contentWindow?.postMessage(JSON.stringify({event:'command',func,args}),origin);}
  function seek(){if(!ready.current||pending.current===null)return;awaiting.current=pending.current;command('seekTo',[pending.current,true]);if(!playing.current)command('pauseVideo');pending.current=null;}
  function listen(){frame.current?.contentWindow?.postMessage(JSON.stringify({event:'listening',id:`lecture-${video.id}`}),origin);for(const event of ['onReady','onStateChange','onError'])command('addEventListener',[event]);}
  useEffect(()=>{
    boundary.current=end;
    const key=`${start}:${end??''}:${seekVersion}`;
    if(last.current!==key){last.current=key;reportTime.current=start;pending.current=start;seek();}
  },[start,end,seekVersion]);
  useEffect(()=>{
    let playerState=-1;
    let reported=false, reporting=false, retryAt=0;
    function updateState(state:number){
      playing.current=state===1||state===3;
      if(state===0||state===2||state===5)reported=false;
      playerState=state;
    }
    function reportPlaying(){
      if(!trackStudy||playerState!==1||reporting||reported||performance.now()<retryAt)return;
      reporting=true;
      void reportVideoStart(video.id).then(()=>{reported=playerState===1||playerState===3;})
        .catch(()=>{retryAt=performance.now()+5_000;}).finally(()=>{reporting=false;});
    }
    function message(e:MessageEvent){
      if(e.source!==frame.current?.contentWindow||![origin,'https://www.youtube.com'].includes(e.origin))return;
      try{
        const data=typeof e.data==='string'?JSON.parse(e.data):e.data;
        if(data.event==='onError'){setFailed(true);return;}
        if(data.event==='onStateChange'&&typeof data.info==='number'){
          updateState(data.info);
          reportPlaying();
        }
        if(data.event==='infoDelivery'||data.event==='initialDelivery'){
          if(typeof data.info?.playerState==='number')updateState(data.info.playerState);
          if(awaiting.current!=null&&Math.abs(data.info?.currentTime-awaiting.current)<2)awaiting.current=null;
          if(reportIssue&&awaiting.current===null&&Number.isFinite(data.info?.currentTime)){
            reportTime.current=Math.max(0,Math.min(Math.floor(data.info.currentTime),(video.duration_seconds??86401)-1));
          }
          if(awaiting.current===null&&boundary.current!=null&&data.info?.currentTime>=boundary.current&&playing.current){
            command('pauseVideo');
          }else reportPlaying();
        }
        if(['onReady','initialDelivery','onStateChange','infoDelivery'].includes(data.event)){ready.current=true;seek();}
      }catch{/* Ignore unrelated iframe messages. */}
    }
    window.addEventListener('message',message);
    const timer=setInterval(()=>{if(!ready.current)listen();},500);
    return()=>{
      clearInterval(timer);window.removeEventListener('message',message);
    };
  },[video.id,trackStudy,reportIssue,video.duration_seconds]);
  return <><div className="theory-player">{failed?<p role="alert">Вбудований перегляд недоступний. Відкрийте лекцію на YouTube.</p>:<iframe ref={frame} src={src} title={video.title} allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; web-share" allowFullScreen referrerPolicy="strict-origin-when-cross-origin" onLoad={listen}/>}</div>
    <a className="lecture-youtube-link" href={`https://www.youtube.com/watch?v=${video.youtube_id}&t=${start}s`} target="_blank" rel="noreferrer">Відкрити на YouTube <ExternalLink size={14}/></a>
    {reportIssue&&<div><ProblemReportButton context={()=>({kind:'video',video_id:video.id,start:reportTime.current})}/></div>}
  </>;
}
