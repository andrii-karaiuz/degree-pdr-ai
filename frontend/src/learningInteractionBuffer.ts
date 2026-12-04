import { ApiError, personal } from './api';

export type Sample = {
  wall_ms?:number;active_ms?:number;explanation_ms?:number;image_ms?:number;
  hover_ms?:number;hovers?:number;switches?:number;hover_returns?:number;
};
export type Interaction = ({
  kind:'view';mouse_supported:boolean;
}|{
  kind:'move';destination_id:number;
}|({kind:'sample'}&Sample)|{
  kind:'explanation'|'leave'|'theory';
}|{
  kind:'image';image_media_id:number;
})&{run_id:string;question_id:number;learning_stage?:'completed_review'};

const WEB_CAPTURE=import.meta.env.MODE!=='android'&&import.meta.env.MODE!=='google-play';
export const WEB_TELEMETRY_VERSION=2;
type Event = Interaction&{event_id:string;observed_at:string;telemetry_version?:number};
type Buffered = {event:Event;queuedAt:number};
type Receipt = {accepted:string[]};
export type CaptureStatus='idle'|'waiting'|'discarded';
const LEGACY_STORAGE='pdr:learning-events:v1:';
const STORAGE=WEB_CAPTURE?'pdr:learning-events:v2:':LEGACY_STORAGE;
const MAX_AGE=24*60*60*1000;
const LIMIT=600;
export const CONSENT_CHANGED='pdr:learning-consent-changed';

function storageKeys(){
  try{return Object.keys(localStorage).filter(key=>key.startsWith(STORAGE)||key.startsWith(LEGACY_STORAGE));}
  catch{return [];}
}
function remove(key:string){try{localStorage.removeItem(key);}catch{/* Use the memory queue. */}}

export function announceConsentChange(revoked:boolean){
  const detail=revoked?'revoked':'changed';
  if(revoked)discardLearningBuffer();
  window.dispatchEvent(new CustomEvent(CONSENT_CHANGED,{detail}));
  try{localStorage.setItem(CONSENT_CHANGED,`${detail}:${Date.now()}`);}catch{/* Recheck on focus. */}
}

export function discardLearningBuffer(){
  for(const key of storageKeys())remove(key);
}

export class LearningInteractionBuffer {
  private readonly prefix:string;
  private readonly legacyPrefix:string;
  private readonly memory=new Map<string,Buffered>();
  private timer?:ReturnType<typeof setTimeout>;
  private sending=false;
  private stopped=false;
  private offset:number;
  private backoff=4000;
  private subscribers=new Set<()=>void>();
  private state:CaptureStatus='idle';

  constructor(owner:string,private readonly grant:string,serverTime:string,requestTime:number){
    this.prefix=`${STORAGE}${owner}:${grant}:`;
    this.legacyPrefix=`${LEGACY_STORAGE}${owner}:${grant}:`;
    this.offset=Date.parse(serverTime)-requestTime;
    for(const key of storageKeys())if(!key.startsWith(this.prefix)&&!key.startsWith(this.legacyPrefix))remove(key);
    this.schedule();
  }
  subscribe=(listener:()=>void)=>{this.subscribers.add(listener);return()=>{this.subscribers.delete(listener);};};
  status=()=>this.state;
  available=()=>!this.stopped;

  private setState(state:CaptureStatus){
    this.state=state;
    for(const callback of this.subscribers)callback();
  }
  private forget(key:string){this.memory.delete(key);remove(key);}
  private pending(){
    const all=new Map(this.memory);
    for(const key of storageKeys()){
      if(!key.startsWith(this.prefix)&&!key.startsWith(this.legacyPrefix))continue;
      try{
        const value=localStorage.getItem(key);
        if(!value)continue;
        let target=key;
        if(key.startsWith(this.legacyPrefix)&&this.legacyPrefix!==this.prefix){
          // Copy before removing the old entry. An older open tab only clears its own namespace.
          const migrated=this.prefix+key.slice(this.legacyPrefix.length);
          try{localStorage.setItem(migrated,value);remove(key);target=migrated;}catch{/* Retry from the old entry. */}
        }
        all.set(target,JSON.parse(value) as Buffered);
      }catch{this.forget(key);}
    }
    for(const [key,item] of all)if(!item?.event||!Number.isFinite(item.queuedAt)||Date.now()-item.queuedAt>MAX_AGE){
      all.delete(key);this.forget(key);
    }
    return [...all.entries()].sort((a,b)=>a[1].queuedAt-b[1].queuedAt);
  }
  record(input:Interaction){
    if(this.stopped)return;
    const id=crypto.randomUUID(), now=Date.now();
    const entry:Buffered={event:{...input,event_id:id,observed_at:new Date(now+this.offset).toISOString(),
      ...(WEB_CAPTURE||input.learning_stage?{telemetry_version:WEB_TELEMETRY_VERSION}:{})},queuedAt:now};
    const key=this.prefix+id;
    try{localStorage.setItem(key,JSON.stringify(entry));}
    catch{this.memory.set(key,entry);}
    this.schedule();
  }
  private schedule(delay=this.backoff){
    if(!this.stopped&&!this.timer)this.timer=setTimeout(()=>{this.timer=undefined;void this.flush();},delay);
  }
  async flush(keepalive=false){
    if(this.stopped||this.sending)return;
    clearTimeout(this.timer);this.timer=undefined;
    const items=this.pending();
    if(items.length>LIMIT)for(const [key] of items.splice(0,items.length-LIMIT))this.forget(key);
    const chunk=items.slice(0,20);
    if(!chunk.length)return;
    this.sending=true;
    try{
      const reply=await personal<Receipt>('/api/account/analytics/interactions',{
        method:'POST',keepalive,body:JSON.stringify({version:1,grant:this.grant,events:chunk.map(([,value])=>value.event)}),
      },false);
      const accepted=new Set(reply.accepted);
      for(const [key] of chunk)this.forget(key);
      if(!this.stopped)this.setState(chunk.every(([,value])=>accepted.has(value.event.event_id))?'idle':'discarded');
      this.backoff=4000;
      if(items.length>chunk.length)this.schedule(100);
    }catch(error){
      if(this.stopped)return;
      if(error instanceof ApiError&&(error.status===401||error.status===403)){
        this.stop(true);
        return;
      }
      if(error instanceof ApiError&&error.status===422){
        for(const [key] of chunk)this.forget(key);
        this.setState('discarded');
        if(items.length>chunk.length)this.schedule(100);
        return;
      }
      this.setState('waiting');
      this.backoff=Math.min(60000,this.backoff*2);
      this.schedule();
    }finally{
      this.sending=false;
      if(!this.stopped&&this.pending().length)this.schedule();
    }
  }
  stop(discard:boolean){
    clearTimeout(this.timer);this.timer=undefined;
    this.stopped=true;
    if(discard){for(const key of storageKeys())if(key.startsWith(this.prefix)||key.startsWith(this.legacyPrefix))remove(key);this.memory.clear();}
  }
}
