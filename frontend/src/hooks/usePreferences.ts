import { useEffect, useRef, useState } from 'react';
import { ensureSession, personal } from '../api';
import { WEB_DEFAULT_PREFERENCES as DEFAULT_PREFERENCES } from '../preferences';
import type { Preferences } from '../preferences';
import { normalizeCategories, useCategories } from './useCategories';
import type { CategoryCode } from '../types';

export function usePreferenceAppearance(value:Preferences){
  useEffect(()=>{
    const root=document.documentElement,media=window.matchMedia?.('(prefers-color-scheme: dark)');
    function apply(){root.dataset.colorScheme=value.color_scheme;root.dataset.theme=value.color_scheme==='system'?(media?.matches?'dark':'light'):value.color_scheme;root.dataset.textSize=value.text_size;}
    apply();media?.addEventListener?.('change',apply);return()=>media?.removeEventListener?.('change',apply);
  },[value.color_scheme,value.text_size]);
}

export function usePreferences({readOnly=false}:{readOnly?:boolean}={}){
  const legacy=useCategories();
  const [value,setValue]=useState<Preferences>(()=>({...DEFAULT_PREFERENCES,categories:legacy.categories}));
  const current=useRef(value);const [loading,setLoading]=useState(true);const [saving,setSaving]=useState(false);const [error,setError]=useState('');const [revision,setRevision]=useState(0);
  const queue=useRef(Promise.resolve());const writes=useRef(0);const signedIn=useRef(false);
  function accept(next:Preferences){
    const normalized=normalizeCategories(next.categories);
    // Saving appearance or confirming an identical cached selection must not
    // reload topic/search lists or discard a visible settings form.
    const categories=normalized.join(',')===current.current.categories.join(',')?current.current.categories:normalized;
    next={...next,categories};current.current=next;setValue(next);if(!readOnly&&!signedIn.current)legacy.save(categories);
  }
  useEffect(()=>{
    const controller=new AbortController();setLoading(true);setError('');
    void ensureSession().then(session=>{
      signedIn.current=!!session.account?.authenticated;
      return personal<Preferences>('/api/me/preferences',{signal:controller.signal});
    }).then(async next=>{
      if(controller.signal.aborted)return;
      // One-time import of the old device selection, only for a profile without
      // server preferences. An initialized PostgreSQL record always wins.
      if(!readOnly&&!signedIn.current&&!next.initialized&&legacy.categories.length){
        try{next=await personal<Preferences>('/api/me/preferences',{method:'PATCH',signal:controller.signal,body:JSON.stringify({categories:legacy.categories,expected_revision:0})});}
        catch(e){if(controller.signal.aborted)return;next=await personal<Preferences>('/api/me/preferences',{signal:controller.signal});if(!next.initialized)throw e;}
      }
      if(!controller.signal.aborted)accept(next);
    }).catch(e=>{if(!controller.signal.aborted)setError((e as Error).message);}).finally(()=>{if(!controller.signal.aborted)setLoading(false);});
    return()=>controller.abort();
  // This effect intentionally imports the pre-mount legacy snapshot once.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  },[revision]);
  usePreferenceAppearance(value);
  async function update(patch:Partial<Preferences>){
    writes.current++;setSaving(true);setError('');let success=false;
    // Keep switches/selects responsive during the request. Category membership
    // changes only after PostgreSQL accepts it. A failed write restores truth.
    const optimistic={...patch};delete optimistic.categories;setValue(v=>({...v,...optimistic}));
    const operation=queue.current.catch(()=>{}).then(async()=>{
      try{const next=await personal<Preferences>('/api/me/preferences',{method:'PATCH',body:JSON.stringify({...patch,expected_revision:current.current.revision})});accept(next);success=true;}
      catch(e){setValue(current.current);setError((e as Error).message);}
      finally{writes.current--;setSaving(writes.current>0);}
    });queue.current=operation;await operation;return success;
  }
  async function reset(){setSaving(true);setError('');try{accept(await personal<Preferences>('/api/me/preferences/reset',{method:'POST'}));return true;}catch(e){setError((e as Error).message);return false;}finally{setSaving(false);}}
  return {value,categories:value.categories,loading,saving,error,storageWarning:error||(legacy.storageWarning?'Локальний кеш браузера недоступний. Постійні налаштування зберігаються на сервері.':''),save:(codes:CategoryCode[])=>update({categories:codes}),update,reset,acceptServer:accept,reload:()=>setRevision(n=>n+1)};
}
