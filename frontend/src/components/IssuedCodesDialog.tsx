import { useEffect, useRef, useState } from 'react';
import { Copy, Download, X } from 'lucide-react';
import { studentNumber } from '../schoolAdmin';
import type { IssuedCode } from '../schoolAdmin';

export function IssuedCodesDialog({ items, onClose }: { items:IssuedCode[]; onClose:()=>void }) {
  const dialog=useRef<HTMLDialogElement>(null);
  const [notice,setNotice]=useState('');
  const returnFocus=useRef(document.activeElement as HTMLElement|null);
  useEffect(()=>{
    const element=dialog.current;
    element?.showModal();
    return ()=>{element?.close();returnFocus.current?.focus();};
  },[]);
  async function copy(value:string) {
    try {await navigator.clipboard.writeText(value);setNotice('Код'+(value.includes('\n')?'и':'')+' скопійовано.');}
    catch {setNotice('Не вдалося скопіювати. Виділіть код вручну або завантажте CSV.');}
  }
  function download() {
    // Quote every field and neutralize spreadsheet formulas in buyer names.
    const cell=(value:string)=>'"'+value.replace(/^[=+@\-\t\r]/,"'$&").replaceAll('"','""')+'"';
    const text='\ufeff'+['Номер учня,Код доступу,Покупець',...items.map(item=>
      [studentNumber(item.number),item.code,item.full_name||''].map(cell).join(','))].join('\r\n')+'\r\n';
    const url=URL.createObjectURL(new Blob([text],{type:'text/csv;charset=utf-8'}));
    const link=document.createElement('a');
    link.href=url;link.download='pdr-access-codes.csv';link.click();
    window.setTimeout(()=>URL.revokeObjectURL(url),1000);
  }
  const single=items.length===1?items[0]:null;
  return <dialog ref={dialog} className="confirm-dialog issued-codes-dialog" aria-labelledby="issued-codes-title"
    onCancel={event=>{event.preventDefault();onClose();}}>
    <button className="dialog-close" aria-label="Закрити коди" onClick={onClose}><X size={20}/></button>
    <h2 id="issued-codes-title">{single?'Код доступу':'Створено кодів: '+items.length}</h2>
    {single?<div className="issued-code-single">
      <p>Учень {studentNumber(single.number)}{single.full_name?' · '+single.full_name:''}</p>
      <code className="issued-code-value">{single.code}</code>
      <button className="button primary" autoFocus onClick={()=>void copy(single.code)}><Copy size={18}/>Копіювати код</button>
    </div>:<div className="issued-codes-table"><table>
      <thead><tr><th>№ учня</th><th>Покупець</th><th>Код доступу</th><th><span className="sr-only">Копіювання</span></th></tr></thead>
      <tbody>{items.map(item=><tr key={item.number}>
        <td>{studentNumber(item.number)}</td><td>{item.full_name||'—'}</td><td><code>{item.code}</code></td>
        <td><button className="admin-icon-button" aria-label={'Копіювати код учня '+studentNumber(item.number)} onClick={()=>void copy(item.code)}><Copy size={18}/></button></td>
      </tr>)}</tbody>
    </table></div>}
    <p>Передайте цей код учню для активації доступу в Параметрах</p>
    <p className="admin-hint">Невикористаний код можна знову переглянути в «Кодах доступу» після підтвердження особи.</p>
    {notice&&<p role="status">{notice}</p>}
    <div className="admin-actions">
      {!single&&<button className="button primary" autoFocus onClick={()=>void copy(items.map(item=>item.code).join('\n'))}>Копіювати всі коди</button>}
      <button className="button secondary" onClick={download}><Download size={17}/>Завантажити CSV</button>
      <button className="button secondary" onClick={onClose}>Готово</button>
    </div>
  </dialog>;
}
