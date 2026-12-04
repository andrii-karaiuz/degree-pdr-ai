import {useEffect,useState} from 'react';

export const apiUnreachable='pdr-api-unreachable';

export function studyRequiresBrowser(){
  return import.meta.env.MODE==='android' && /(?:^|\s)PDRStudyWebOnly(?:\s|$)/.test(navigator.userAgent);
}

export function useAndroidConnection(enabled:boolean){
  const [connected,setConnected]=useState<boolean>();
  useEffect(()=>{
    if(!enabled)return;
    let disposed=false;
    let pending:AbortController|undefined;
    async function probe(){
      if(pending||document.visibilityState==='hidden')return;
      const controller=new AbortController();
      pending=controller;
      const timeout=window.setTimeout(()=>controller.abort(),3000);
      try {
        const response=await fetch('/api/health',{cache:'no-store',signal:controller.signal});
        if(!disposed)setConnected(response.ok);
      }catch{
        if(!disposed)setConnected(false);
      }finally{clearTimeout(timeout);pending=undefined;}
    }
    const events=['online','offline','focus',apiUnreachable];
    for(const name of events)window.addEventListener(name,probe);
    document.addEventListener('visibilitychange',probe);
    const interval=window.setInterval(probe,10000);
    void probe();
    return ()=>{
      disposed=true;pending?.abort();clearInterval(interval);
      for(const name of events)window.removeEventListener(name,probe);
      document.removeEventListener('visibilitychange',probe);
    };
  },[enabled]);
  return connected;
}

export function offlineDestination(route:string){
  if(route==='#pilot')return '#offline/pilot';
  if(route.startsWith('#theory'))return '#offline/'+route.slice(1);
  if(route.startsWith('#exam'))return '#offline/exam';
  if(route.startsWith('#parameters'))return '#offline/'+(route.split('/')[1]||'cabinet');
  if(route==='#notifications')return '#offline/inbox';
  return '#offline/tests';
}
