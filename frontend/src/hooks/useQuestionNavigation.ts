import { useCallback, useLayoutEffect, useRef, useState } from 'react';

const AUTO_DELAY=900;
// A second tap can land on a different control after the question scrolls to the top.
const REPEAT_DELAY=250;

export function useQuestionNavigation(position:string,blocked:boolean){
  const [scheduled,setScheduled]=useState<string|null>(null);
  const current=useRef(position);
  const locked=useRef(false);
  const unavailable=useRef(blocked);
  const waiting=useRef<ReturnType<typeof setTimeout>|null>(null);
  const lastAdvance=useRef(-Infinity);
  unavailable.current=blocked;

  const cancel=useCallback(()=>{
    if(waiting.current!==null){clearTimeout(waiting.current);waiting.current=null;}
    setScheduled(null);
  },[]);
  useLayoutEffect(()=>{
    current.current=position;locked.current=false;
    cancel();
    return()=>{current.current='';if(waiting.current!==null){clearTimeout(waiting.current);waiting.current=null;}};
  },[position,cancel]);

  function transition(action:()=>void,override=false){
    if(current.current!==position||locked.current||unavailable.current||!override&&waiting.current!==null)return false;
    cancel();
    locked.current=true;
    action();
    return true;
  }
  return {
    automatic:scheduled===position,
    cancel,
    schedule(action:()=>void){
      if(current.current!==position||locked.current||waiting.current!==null)return;
      setScheduled(position);
      waiting.current=setTimeout(()=>{
        waiting.current=null;
        setScheduled(null);
        if(current.current!==position||locked.current||unavailable.current)return;
        locked.current=true;
        lastAdvance.current=performance.now();
        action();
      },AUTO_DELAY);
    },
    transition,
    advance(detail:number,action:()=>void){
      if(detail>1||performance.now()-lastAdvance.current<REPEAT_DELAY)return false;
      return transition(()=>{lastAdvance.current=performance.now();action();});
    },
    acceptAnswer(detail:number){
      return detail===0||detail===1&&performance.now()-lastAdvance.current>=REPEAT_DELAY;
    },
    allowAdvance(){lastAdvance.current=-Infinity;},
    release(){if(current.current===position)locked.current=false;},
    pending(){return waiting.current!==null;},
    atPosition(){return current.current===position&&!locked.current;},
  };
}
