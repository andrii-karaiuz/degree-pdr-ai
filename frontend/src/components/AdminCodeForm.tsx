import { useState } from 'react';
import type { FormEvent } from 'react';
import { accountCall } from '../accountApi';
import type { IssuedCode } from '../schoolAdmin';

export function CodeForm({onIssued}:{onIssued:(items:IssuedCode[])=>void}){
  const [count,setCount]=useState('1'),[code,setCode]=useState(''),[busy,setBusy]=useState(false);
  const [error,setError]=useState(''),[notice,setNotice]=useState('');
  async function issue(event:FormEvent){
    event.preventDefault();setBusy(true);setError('');setNotice('');
    try{
      const result=await accountCall<{items:IssuedCode[]}>('/admin/codes','POST',{count:code?1:Number(count),code:code||null});
      setNotice('Створено '+result.items.length+' кодів');setCode('');onIssued(result.items);
    }catch(failure){setError((failure as Error).message);}finally{setBusy(false);}
  }
  return <section className="admin-card" aria-label="Створення кодів">
    <form className="admin-fields admin-toolbar" onSubmit={issue}>
      <label>Кількість кодів<input type="number" min="1" max="1000" value={code?'1':count} disabled={busy||!!code} onChange={e=>setCount(e.target.value)} required/></label>
      <label>Власний код<input value={code} onChange={e=>setCode(e.target.value)} pattern="[0-9]{8}" maxLength={8} inputMode="numeric" placeholder="8 цифр" disabled={busy}/></label>
      <button className="button primary" disabled={busy}>Створити коди</button>
    </form>{notice&&<p role="status">{notice}</p>}{error&&<p role="alert">{error}</p>}
  </section>;
}
