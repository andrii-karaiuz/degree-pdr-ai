import { useEffect, useRef } from 'react';
import { accountCall } from '../accountApi';

const IDLE_AFTER=60_000;
type TimeBucket='under_5s'|'5_to_15s'|'15_to_45s'|'over_45s';

export class ActiveAnswerTime {
  private elapsed=0;
  private last:number;
  private idleAt:number;
  private active=false;

  constructor(now:number){
    this.last=now;
    this.idleAt=now+IDLE_AFTER;
  }

  update(now:number,active:boolean,activity=false){
    if(this.active)this.elapsed+=Math.max(0,Math.min(now,this.idleAt)-this.last);
    this.last=now;
    this.active=active;
    if(activity)this.idleAt=now+IDLE_AFTER;
  }

  bucket(now:number):TimeBucket|undefined{
    this.update(now,false);
    if(this.elapsed<=0)return undefined;
    if(this.elapsed<5_000)return 'under_5s';
    if(this.elapsed<15_000)return '5_to_15s';
    if(this.elapsed<45_000)return '15_to_45s';
    return 'over_45s';
  }
}

export function useReviewAnswerTime(enabled:boolean,questionId:number,ready:boolean,paused:boolean){
  const clocks=useRef(new Map<number,ActiveAnswerTime>());
  const frozen=useRef(new Map<number,TimeBucket|undefined>());
  useEffect(()=>{
    if(!enabled)return;
    const now=performance.now();
    const clock=clocks.current.get(questionId)??new ActiveAnswerTime(now);
    clocks.current.set(questionId,clock);
    const isActive=()=>ready&&!paused&&document.visibilityState==='visible'&&document.hasFocus()&&
      !document.querySelector('dialog[open], [role="dialog"][aria-modal="true"]');
    const sync=()=>clock.update(performance.now(),isActive());
    const activity=()=>clock.update(performance.now(),isActive(),true);
    clock.update(now,isActive(),ready&&!paused);
    document.addEventListener('visibilitychange',sync);
    window.addEventListener('focus',activity);
    window.addEventListener('blur',sync);
    document.addEventListener('pointerdown',activity,{passive:true});
    const dialogs=new MutationObserver(sync);
    dialogs.observe(document.body,{subtree:true,childList:true,attributes:true,attributeFilter:['open','aria-modal']});
    return()=>{
      clock.update(performance.now(),false);
      document.removeEventListener('visibilitychange',sync);
      window.removeEventListener('focus',activity);
      window.removeEventListener('blur',sync);
      document.removeEventListener('pointerdown',activity);
      dialogs.disconnect();
    };
  },[enabled,questionId,ready,paused]);
  return {
    capture(){
      if(enabled&&!frozen.current.has(questionId))
        frozen.current.set(questionId,clocks.current.get(questionId)?.bucket(performance.now()));
    },
    save(attemptId?:string){
      const bucket=frozen.current.get(questionId);
      if(!enabled||!attemptId||!bucket)return;
      frozen.current.delete(questionId);
      void accountCall('/analytics/answer-time','POST',{attempt_id:attemptId,bucket})
        .catch(()=>{ /* A missing optional sample must never affect the saved answer. */ });
    },
  };
}
