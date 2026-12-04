import { createContext, useCallback, useContext, useEffect, useRef, useState, useSyncExternalStore } from 'react';
import type { ReactNode } from 'react';
import { accountCall } from '../accountApi';
import { CONSENT_CHANGED, LearningInteractionBuffer } from '../learningInteractionBuffer';
import type { Interaction, Sample } from '../learningInteractionBuffer';

const Context=createContext<LearningInteractionBuffer|null>(null);

export function LearningCapture({owner,children}:{owner?:string;children:ReactNode}){
  const [connection,setConnection]=useState<{owner:string;buffer:LearningInteractionBuffer}|null>(null);
  useEffect(()=>{
    if(!owner)return;
    let buffer:LearningInteractionBuffer|undefined;
    let grant:string|null=null;
    let generation=0;
    let alive=true;
    async function check(){
      const token=++generation, started=Date.now();
      try{
        const next=await accountCall<{grant:string|null;server_time:string}>('/analytics/capture');
        if(!alive||token!==generation)return;
        if(grant===next.grant&&buffer?.available())return;
        buffer?.stop(true);grant=next.grant;
        buffer=grant?new LearningInteractionBuffer(owner!,grant,next.server_time,Math.round((started+Date.now())/2)):undefined;
        setConnection(buffer?{owner:owner!,buffer}:null);
      }catch{/* The server still rejects submissions without a current grant. */}
    }
    const recheck=()=>{void check();};
    const online=()=>{recheck();void buffer?.flush();};
    function changed(revoked:boolean){
      if(revoked){generation++;buffer?.stop(true);buffer=undefined;grant=null;setConnection(null);}
      recheck();
    }
    const local=(event:Event)=>changed((event as CustomEvent<string>).detail==='revoked');
    const shared=(event:StorageEvent)=>{
      if(event.key===CONSENT_CHANGED)changed(!!event.newValue?.startsWith('revoked:'));
    };
    recheck();
    const timer=setInterval(recheck,60000);
    window.addEventListener('focus',recheck);
    window.addEventListener('online',online);
    window.addEventListener(CONSENT_CHANGED,local);
    window.addEventListener('storage',shared);
    return()=>{
      alive=false;buffer?.stop(false);clearInterval(timer);
      window.removeEventListener('focus',recheck);window.removeEventListener('online',online);
      window.removeEventListener(CONSENT_CHANGED,local);window.removeEventListener('storage',shared);
    };
  },[owner]);
  return <Context.Provider value={owner&&connection?.owner===owner?connection.buffer:null}>{children}</Context.Provider>;
}

type State={foreground:boolean;answered:boolean;blocked:boolean;explanation:boolean;zoom:boolean};
const MAX_STEP=16000;
const IDLE=60000;

/** A visit uses a monotonic clock. Checkpoints drain it and are safe to replay. */
export class QuestionInteractionClock {
  private last:number;
  private idleAt:number;
  private wall=0;
  private active=0;
  private explanation=0;
  private image=0;
  private hover=0;
  private entries=0;
  private changes=0;
  private returns=0;
  private hovered:number|null=null;
  private previous:number|null=null;
  private seen=new Set<number>();

  constructor(now:number,private state:State){
    this.last=now;this.idleAt=now+IDLE;
  }
  update(now:number,next=this.state,activity=false){
    const span=Math.max(0,Math.min(now,this.idleAt)-this.last);
    // A suspended JS task cannot attest what happened during a long gap.
    const duration=span<=MAX_STEP?span:0;
    const {foreground,answered,blocked,explanation,zoom}=this.state;
    if(!answered&&!blocked){
      this.wall+=duration;
      if(foreground&&!explanation&&!zoom){
        this.active+=duration;
        if(this.hovered!==null)this.hover+=duration;
      }
    }
    if(foreground&&!blocked){
      if(zoom)this.image+=duration;
      else if(explanation)this.explanation+=duration;
    }
    if(!next.foreground||next.blocked||next.answered||next.zoom||next.explanation)this.hovered=null;
    if(activity)this.idleAt=now+IDLE;
    this.last=now;this.state=next;
  }
  point(now:number,ordinal:number|null){
    this.update(now,this.state,true);
    if(ordinal===this.hovered)return;
    this.hovered=ordinal;
    const {foreground,answered,blocked,explanation,zoom}=this.state;
    if(ordinal===null||!foreground||answered||blocked||explanation||zoom){this.hovered=null;return;}
    this.entries++;
    if(this.previous!==null&&this.previous!==ordinal)this.changes++;
    if(this.seen.has(ordinal))this.returns++;
    this.seen.add(ordinal);this.previous=ordinal;
  }
  drain(now:number):Sample|null{
    this.update(now);
    const duration=(value:number)=>Math.min(20000,Math.round(value));
    const result:Sample={};
    if(this.wall>=1)Object.assign(result,{wall_ms:duration(this.wall),active_ms:duration(this.active)});
    if(this.explanation>=1)result.explanation_ms=duration(this.explanation);
    if(this.image>=1)result.image_ms=duration(this.image);
    if(this.entries||this.hover>=1)Object.assign(result,{hover_ms:duration(this.hover),
      hovers:Math.min(this.entries,1000),switches:Math.min(this.changes,1000),hover_returns:Math.min(this.returns,1000)});
    this.wall=this.active=this.explanation=this.image=this.hover=this.entries=this.changes=this.returns=0;
    return Object.keys(result).length?result:null;
  }
}

const noSubscribe=()=>()=>{};
const idle=()=>'idle' as const;
const foreground=()=>document.visibilityState==='visible'&&document.hasFocus();

export function useSessionInteractions({run,question,enabled=true,answered,blocked,explanation=false,completedReview=false}:{
  run:string;question:number;enabled?:boolean;answered:boolean;blocked:boolean;explanation?:boolean;completedReview?:boolean;
}){
  const capture=useContext(Context);
  const buffer=enabled?capture:null;
  const mouseSupported=!!buffer&&typeof matchMedia==='function'&&matchMedia('(any-hover: hover) and (any-pointer: fine)').matches;
  const status=useSyncExternalStore(buffer?.subscribe??noSubscribe,buffer?.status??idle,idle);
  const [readyId,setReadyId]=useState<number|null>(null);
  const [zoom,setZoom]=useState(false);
  const current=useRef<{clock:QuestionInteractionClock;question:number;sample:()=>void;lifecycle:(hide:boolean)=>void}|null>(null);
  const terminal=useRef<string|null>(null);
  const state=useRef<State>({foreground:false,answered,blocked,explanation,zoom});
  state.current={foreground:false,answered,blocked,explanation,zoom};
  const onReady=useCallback((id:number,ready:boolean)=>setReadyId(ready?id:null),[]);
  const ready=readyId===question;
  const captureEvent=useCallback((event:Interaction)=>{
    buffer?.record(completedReview?{...event,learning_stage:'completed_review'}:event);
  },[buffer,completedReview]);

  useEffect(()=>{
    if(!buffer||!ready)return;
    const makeState=()=>({...state.current,foreground:foreground()});
    let clock:QuestionInteractionClock|undefined;
    let timer:ReturnType<typeof setInterval>|undefined;
    let hidden=false;
    const sample=()=>{
      const value=clock?.drain(performance.now());
      if(value)captureEvent({run_id:run,question_id:question,kind:'sample',...value});
    };
    function sync(activity=false){clock?.update(performance.now(),makeState(),activity);}
    const lifecycle=(hide:boolean)=>{
      if(!clock||hidden===hide)return;
      hidden=hide;sync(!hide);sample();
      if(hide){
        if(!completedReview&&terminal.current!==run)buffer.record({run_id:run,question_id:question,kind:'leave'});
        void buffer.flush(true);
      }else view();
    };
    function view(){
      if(!completedReview)buffer?.record({run_id:run,question_id:question,kind:'view',mouse_supported:mouseSupported});
    }
    function begin(){
      if(clock||document.visibilityState!=='visible')return;
      clock=new QuestionInteractionClock(performance.now(),makeState());
      current.current={clock,question,sample,lifecycle};
      view();
      timer=setInterval(sample,12000);
    }
    const start=setTimeout(begin,0);
    const focus=()=>{begin();sync(true);};
    const visibility=()=>{begin();sync(foreground());sample();};
    const hide=()=>lifecycle(true);
    const show=(event:PageTransitionEvent)=>{if(event.persisted)lifecycle(false);};
    document.addEventListener('visibilitychange',visibility);
    window.addEventListener('focus',focus);window.addEventListener('blur',visibility);
    window.addEventListener('pagehide',hide);window.addEventListener('pageshow',show);
    return()=>{
      clearTimeout(start);clearInterval(timer);sample();
      document.removeEventListener('visibilitychange',visibility);
      window.removeEventListener('focus',focus);window.removeEventListener('blur',visibility);
      window.removeEventListener('pagehide',hide);window.removeEventListener('pageshow',show);
      if(current.current?.clock===clock)current.current=null;
    };
  },[buffer,ready,question,run,mouseSupported,completedReview,captureEvent]);

  useEffect(()=>{
    if(current.current?.question!==question)return;
    current.current.clock.update(performance.now(),{...state.current,foreground:foreground()});
    if(completedReview&&!explanation&&!zoom){current.current.sample();void buffer?.flush();}
  },[question,answered,blocked,explanation,zoom,completedReview,buffer]);

  function action(kind:'explanation'|'theory'){
    if(ready)captureEvent({run_id:run,question_id:question,kind});
  }
  return {
    status,zoomOpen:zoom,onReady:buffer?onReady:undefined,
    onZoom(open:boolean,mediaId?:number){
      if(open&&mediaId&&ready)captureEvent({run_id:run,question_id:question,kind:'image',image_media_id:mediaId});
      setZoom(open);
    },
    point:mouseSupported?(ordinal:number|null)=>current.current?.clock.point(performance.now(),ordinal):undefined,
    action,
    move(destination:number){
      if(!buffer||question===destination)return;
      current.current?.sample();
      buffer.record({run_id:run,question_id:question,kind:'move',destination_id:destination});
    },
    answerStarted(){current.current?.sample();},
    flush(){void buffer?.flush();},
    interrupted(){current.current?.lifecycle(true);},
    completed(){terminal.current=run;current.current?.sample();void buffer?.flush(true);},
  };
}

export function InteractionStatus({value}:{value:'idle'|'waiting'|'discarded'}){
  if(value==='idle')return null;
  return <p className="cabinet-muted" role="status">{value==='waiting'?
    'Додаткова аналітика очікує синхронізації.':'Частину додаткових показників сервер не прийняв.'}</p>;
}
