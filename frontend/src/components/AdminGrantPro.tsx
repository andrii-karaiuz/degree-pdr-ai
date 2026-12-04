import { useEffect, useRef, useState } from 'react';
import { accountCall } from '../accountApi';
import type { AccountAccess } from '../api';
import type { User } from './AdminUsers';
import { AdminConfirmation } from './AdminConfirmation';
import { CodeForm } from './AdminCodeForm';
import { studentNumber } from '../schoolAdmin';

type FreeCode={id:string;number:number;code:string;buyer:string};
export function AdminGrantPro({user,account,onAccount,onGranted,onCancel}:{
  user:User;account:AccountAccess;onAccount:(value:AccountAccess)=>void;onGranted:(user:User)=>void;onCancel:()=>void;
}){
  const [search,setSearch]=useState(''),[query,setQuery]=useState(''),[offset,setOffset]=useState(0),[revision,setRevision]=useState(0);
  const [page,setPage]=useState<{items:FreeCode[];has_more:boolean}>(),[selected,setSelected]=useState<FreeCode>();
  const [creating,setCreating]=useState(false),[confirmed,setConfirmed]=useState(false),[busy,setBusy]=useState(false);
  const [loading,setLoading]=useState(false),[error,setError]=useState('');
  const created=useRef<string|undefined>(undefined);
  useEffect(()=>{const timer=setTimeout(()=>{setQuery(search.trim());setOffset(0);},250);return()=>clearTimeout(timer);},[search]);
  useEffect(()=>{
    let active=true;setLoading(true);
    const params=new URLSearchParams({q:query,offset:String(offset)});
    void accountCall<{items:FreeCode[];has_more:boolean}>('/admin/users/'+user.id+'/available-codes?'+params)
      .then(result=>{if(active){setPage(result);if(created.current){
        const code=result.items.find(item=>item.code===created.current);
        if(code){setSelected(code);setConfirmed(false);created.current=undefined;}
      }}}).catch(e=>{if(active)setError(e.message);}).finally(()=>{if(active)setLoading(false);});
    return()=>{active=false;};
  },[user.id,query,offset,revision]);
  function changePage(next:number){
    setSelected(undefined);setConfirmed(false);setOffset(next);
  }
  async function grant(){
    if(!selected||!confirmed||!account.recent_confirmation||busy)return;
    setBusy(true);setError('');
    try{onGranted(await accountCall<User>('/admin/users/'+user.id+'/grant-pro','POST',{code_id:selected.id,confirmed:true}));}
    catch(e){setError((e as Error).message);setSelected(undefined);setConfirmed(false);setRevision(n=>n+1);}
    finally{setBusy(false);}
  }
  return <section className="admin-confirmation admin-grant-pro" aria-label="Надання PRO">
    <h3>Надати PRO</h3>
    <div className="admin-fields">
      <label>Пошук вільного коду<input value={search} maxLength={160} placeholder="Код, № запису або покупець"
        onChange={e=>{setSearch(e.target.value);setSelected(undefined);setConfirmed(false);}}/></label>
      <label>Вільний код<select aria-label="Вільний код" value={selected?.id||''} disabled={busy||loading}
        onChange={e=>{setSelected(page?.items.find(code=>code.id===e.target.value));setConfirmed(false);setError('');}}>
        <option value="">Оберіть код</option>
        {page?.items.map(code=><option value={code.id} key={code.id}>{code.code} · №{studentNumber(code.number)}{code.buyer?' · '+code.buyer:''}</option>)}
      </select></label>
    </div>
    {loading&&<p role="status">Завантажуємо вільні коди…</p>}
    {!loading&&page&&!page.items.length&&<p className="admin-hint">Вільних кодів за цим пошуком немає.</p>}
    {(offset>0||page?.has_more)&&<div className="admin-actions">
      <button type="button" className="text-button" disabled={!offset||loading||busy} onClick={()=>changePage(Math.max(0,offset-25))}>Попередні коди</button>
      <button type="button" className="text-button" disabled={!page?.has_more||loading||busy} onClick={()=>changePage(offset+25)}>Наступні коди</button>
    </div>}
    <button type="button" className="text-button" disabled={busy} onClick={()=>setCreating(value=>!value)}>
      {creating?'Закрити створення коду':'Створити новий код'}</button>
    {creating&&<CodeForm onIssued={items=>{
      const code=items[0]?.code;
      if(!code)return;
      created.current=code;setSearch(code);setQuery(code);setOffset(0);setRevision(n=>n+1);setCreating(false);
    }}/>}
    {selected&&<div className="admin-grant-review">
      <p>Користувач: <strong>{user.full_name||'Без імені'}</strong></p>
      <p>Email: <strong>{user.email||'—'}</strong></p>
      <p>Код доступу: <strong><code>{selected.code}</code></strong></p>
    </div>}
    {!account.recent_confirmation&&<AdminConfirmation account={account} onConfirmed={onAccount}/>}
    <form className="admin-fields" onSubmit={e=>{e.preventDefault();void grant();}}>
      <label className="admin-grant-check"><input type="checkbox" checked={confirmed} disabled={!selected||busy} onChange={e=>setConfirmed(e.target.checked)}/>
        Перевірено користувача та код</label>
      <div className="admin-actions"><button type="button" className="button secondary" disabled={busy} onClick={onCancel}>Скасувати</button>
        <button className="button primary" disabled={busy||!selected||!confirmed||!account.recent_confirmation}>Підтвердити надання PRO</button></div>
    </form>
    {error&&<p role="alert">{error}</p>}
  </section>;
}
