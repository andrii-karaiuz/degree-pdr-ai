import { useEffect, useRef, useState } from 'react';
import { ExternalLink } from 'lucide-react';
import { youtubeEmbed } from '../theory';
import type { Lecture } from '../theory';

const origin='https://www.youtube-nocookie.com';
export function YouTubePlayer({video,start,end,seekVersion=0}:{video:Lecture;start:number;end?:number|null;seekVersion?:number}){
  const frame=useRef<HTMLIFrameElement>(null);
  // Changing a timestamp must not replace/reload the iframe or close theory.
  const [src]=useState(()=>youtubeEmbed(video.youtube_id,start,end));
  const [failed,setFailed]=useState(video.embedding_status==='blocked');
  const ready=useRef(false),playing=useRef(false),pending=useRef<number|null>(null);
  const boundary=useRef(end),last=useRef(`${start}:${end??''}:${seekVersion}`),awaiting=useRef<number|null>(null);
  function command(func:string,args:unknown[]=[]){frame.current?.contentWindow?.postMessage(JSON.stringify({event:'command',func,args}),origin);}
  function seek(){if(!ready.current||pending.current===null)return;awaiting.current=pending.current;command('seekTo',[pending.current,true]);if(!playing.current)command('pauseVideo');pending.current=null;}
  function listen(){frame.current?.contentWindow?.postMessage(JSON.stringify({event:'listening',id:`lecture-${video.id}`}),origin);for(const event of ['onReady','onStateChange','onError'])command('addEventListener',[event]);}
  useEffect(()=>{
    boundary.current=end;
    const key=`${start}:${end??''}:${seekVersion}`;
    if(last.current!==key){last.current=key;pending.current=start;seek();}
  },[start,end,seekVersion]);
  useEffect(()=>{
    function message(e:MessageEvent){
      if(e.source!==frame.current?.contentWindow||![origin,'https://www.youtube.com'].includes(e.origin))return;
      try{
        const data=typeof e.data==='string'?JSON.parse(e.data):e.data;
        if(data.event==='onError'){setFailed(true);return;}
        if(data.event==='onStateChange')playing.current=data.info===1||data.info===3;
        if(data.event==='infoDelivery'){
          if(typeof data.info?.playerState==='number')playing.current=data.info.playerState===1||data.info.playerState===3;
          if(awaiting.current!=null&&Math.abs(data.info?.currentTime-awaiting.current)<2)awaiting.current=null;
          if(awaiting.current===null&&boundary.current!=null&&data.info?.currentTime>=boundary.current&&playing.current)command('pauseVideo');
        }
        if(['onReady','initialDelivery','onStateChange','infoDelivery'].includes(data.event)){ready.current=true;seek();}
      }catch{/* Ignore unrelated iframe messages. */}
    }
    window.addEventListener('message',message);
    const timer=setInterval(()=>{if(!ready.current)listen();},500);
    return()=>{clearInterval(timer);window.removeEventListener('message',message);};
  },[video.id]);
  return <><div className="theory-player">{failed?<p role="alert">Вбудований перегляд недоступний. Відкрийте лекцію на YouTube.</p>:<iframe ref={frame} src={src} title={video.title} allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; web-share" allowFullScreen referrerPolicy="strict-origin-when-cross-origin" onLoad={listen}/>}</div>
    <a className="lecture-youtube-link" href={`https://www.youtube.com/watch?v=${video.youtube_id}&t=${start}s`} target="_blank" rel="noreferrer">Відкрити на YouTube <ExternalLink size={14}/></a></>;
}
