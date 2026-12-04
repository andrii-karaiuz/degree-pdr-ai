import { useState } from 'react';
import { X } from 'lucide-react';
import { accountCall } from '../accountApi';
import { localPurchaseDate } from '../schoolAdmin';

export function InlineBuyer({number,buyer='',purchasedOn,onSaved}:{number:number;buyer?:string;purchasedOn:string|null;onSaved:()=>void}){
  const [editing,setEditing]=useState(false),[name,setName]=useState(''),[busy,setBusy]=useState(false),[error,setError]=useState('');
  async function save(){
    const value=name.trim();
    if(busy||value===buyer)return;
    setBusy(true);setError('');
    try {
      await accountCall('/admin/students/'+number,'PATCH',buyer?{full_name:value}:
        {full_name:value,purchased_on:purchasedOn||localPurchaseDate(),first_assignment:true});
      setEditing(false);onSaved();
    }
    catch(failure){setError((failure as Error).message);}finally{setBusy(false);}
  }
  return <div className="inline-buyer" onClick={e=>e.stopPropagation()} onKeyDown={e=>{e.stopPropagation();if(e.key==='Escape'&&!busy){setEditing(false);setName('');setError('');}}}>
    {editing?<form className="inline-buyer-form" onSubmit={e=>{e.preventDefault();void save();}}>
      <input aria-label={'Покупець запису '+number} autoFocus value={name} onChange={e=>setName(e.target.value)} maxLength={160} disabled={busy} autoComplete="name"/>
      <button className="button secondary inline-buyer-save" type="submit" disabled={busy||name.trim()===buyer}>Зберегти</button>
      <button type="button" className="inline-buyer-cancel" aria-label="Скасувати введення імені" title="Скасувати" disabled={busy} onClick={()=>{setEditing(false);setName('');setError('');}}><X size={17} aria-hidden="true"/></button>
    </form>:<button className="text-button" aria-label={buyer?'Редагувати покупця запису '+number:'Додати покупця до запису '+number}
      onClick={()=>{setName(buyer);setEditing(true);}}>{buyer||'Додати ім’я'}</button>}
    {error&&<p role="alert">{error}</p>}
  </div>;
}
