import { useEffect, useRef, useState } from 'react';
import type { AccountAccess } from '../api';
import { accountCall } from '../accountApi';
import { AdminConfirmation } from './AdminConfirmation';

export function AccountDeletion({account,onDeleted}:{account:AccountAccess;onDeleted:()=>void}) {
  const dialog=useRef<HTMLDialogElement>(null);
  const trigger=useRef<HTMLButtonElement>(null);
  const [open,setOpen]=useState(false),[busy,setBusy]=useState(false),[error,setError]=useState('');
  const [prepared,setPrepared]=useState<{id:string;token:string}>(),[confirmed,setConfirmed]=useState(false),[phrase,setPhrase]=useState('');
  useEffect(()=>{if(open)dialog.current?.showModal();else dialog.current?.close();},[open]);
  function close(){if(!busy){setOpen(false);setPrepared(undefined);setConfirmed(false);setPhrase('');trigger.current?.focus();}}
  async function start(){
    setOpen(true);setBusy(true);setError('');setConfirmed(false);setPhrase('');
    try{setPrepared(await accountCall('/deletion/prepare','POST'));}catch(e){setError((e as Error).message);}finally{setBusy(false);}
  }
  return <><button ref={trigger} type="button" className="text-button account-delete-button" onClick={()=>void start()}>Видалити акаунт</button>
    <dialog ref={dialog} className="confirm-dialog settings-dialog account-deletion" aria-labelledby="delete-account-heading" onCancel={e=>{e.preventDefault();close();}}>
      <h2 id="delete-account-heading">Видалити акаунт?</h2>
      <p>Ваші особисті дані, відповіді, статистику та закладки буде видалено. Доступ PRO припиниться, а всі сеанси завершаться.</p>
      <p>Цю дію неможливо скасувати.</p>
      <p className="account-deletion-note">Історія покупок та адміністративних операцій залишиться для обліку.</p>
      {error&&<p role="alert">{account.admin&&error==='Спочатку призначте іншого адміністратора'&&'Єдиного адміністратора видалити не можна. '}{error}</p>}
      {open&&prepared&&!confirmed&&<AdminConfirmation account={account} requireAdmin={false} onConfirmed={()=>setConfirmed(true)}/>}
      {confirmed&&<p role="status">Особу повторно підтверджено.</p>}
      <label className="clear-confirmation">Для підтвердження введіть ВИДАЛИТИ<input value={phrase} onChange={e=>setPhrase(e.target.value)} autoComplete="off"/></label>
      <div className="dialog-actions"><button className="button secondary" disabled={busy} onClick={close}>Скасувати</button>
        <button className="button primary" disabled={busy||!prepared||!confirmed||phrase!=='ВИДАЛИТИ'} onClick={()=>{
          if(!prepared||busy)return;setBusy(true);setError('');
          void accountCall('/deletion/confirm','POST',{...prepared,phrase}).then(onDeleted).catch(e=>setError(e.message)).finally(()=>setBusy(false));
        }}>{busy?'Зачекайте…':'Видалити акаунт'}</button></div>
    </dialog>
  </>;
}
