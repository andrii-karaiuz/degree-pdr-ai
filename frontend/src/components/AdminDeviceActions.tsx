import { useId, useState } from 'react';
import type { FormEvent } from 'react';
import { accountCall } from '../accountApi';
import { ApiError } from '../api';
import type { AccountAccess } from '../api';
import { adminDate, studentNumber } from '../schoolAdmin';
import type { TrustedDevice } from '../schoolAdmin';
import { AdminConfirmation } from './AdminConfirmation';
import { AdminPhraseField } from './AdminPhraseField';

type Action = 'end_sessions' | 'unbind_devices';
type DateField = 'purchase' | 'access_created' | 'device_connected';
type Selection = { kind:'students'; value:string } | { kind:'date'; field:DateField; date:string };
interface Operation { action:Action; selection:Selection; device_id:string | null }
interface PreviewStudent {
  number:number | null; account_id:string | null; full_name:string; email:string | null;
  protected:boolean; devices:(TrustedDevice & { affected:boolean })[];
}
interface Counts { affected_accounts:number; affected_devices:number }
interface Preview extends Counts {
  students:PreviewStudent[]; matched_accounts:number; matched_devices:number;
  token:string; phrase:string;
}

const labels = { end_sessions:'Завершити сеанси', unbind_devices:'Відв’язати пристрої' } satisfies Record<Action,string>;

export function AdminDeviceActions({ account, onDone }: {
  account:AccountAccess; onDone:()=>void;
}) {
  const titleId=useId();
  const [action,setAction] = useState<Action>('end_sessions');
  const [mode,setMode] = useState<Selection['kind']>('students');
  const [identifiers,setIdentifiers] = useState('');
  const [dateField,setDateField] = useState<DateField>('purchase');
  const [date,setDate] = useState('');
  const [review,setReview] = useState<{operation:Operation;data:Preview}>();
  const [confirmed,setConfirmed] = useState(false);
  const [phrase,setPhrase] = useState('');
  const [reason,setReason] = useState('');
  const [error,setError] = useState('');
  const [result,setResult] = useState<Counts>();
  const [busy,setBusy] = useState(false);

  function clearReview() {
    setReview(undefined); setConfirmed(false); setPhrase(''); setError('');
  }

  async function requestPreview(event: FormEvent) {
    event.preventDefault();
    clearReview();
    setResult(undefined);
    const selection:Selection = mode === 'date'
      ? {kind:'date',field:dateField,date} : {kind:'students',value:identifiers.trim()};
    const operation = { action, selection, device_id:null };
    setBusy(true);
    try {
      const data=await accountCall<Preview>('/admin/device-actions/preview','POST',operation);
      setReview({operation,data});
    }
    catch (failure) { setError((failure as Error).message); }
    finally {setBusy(false);}
  }

  async function execute(event: FormEvent) {
    event.preventDefault();
    if(!review || !confirmed || phrase!==review.data.phrase || !reason.trim()) return;
    setBusy(true);setError('');
    try {
      const outcome=await accountCall<Counts>('/admin/device-actions/execute','POST',{
        ...review.operation,token:review.data.token,phrase,reason:reason.trim(),
      });
      setResult(outcome);clearReview();setReason('');onDone();
    } catch (failure) {
      if (failure instanceof ApiError && failure.status===409) clearReview();
      if (failure instanceof ApiError && failure.status===403) setConfirmed(false);
      setError((failure as Error).message);
    } finally {setBusy(false);}
  }

  return <section className="admin-card admin-operation admin-device-bulk" aria-labelledby={titleId}>
    <h2 id={titleId}>Масові дії з пристроями</h2>
    <form className="admin-fields" onSubmit={requestPreview} onChange={clearReview}>
      <fieldset className="admin-operation-fields" disabled={busy}>
      <label>Дія<select value={action} onChange={e=>setAction(e.target.value as Action)}>
        <option value="end_sessions">{labels.end_sessions}</option>
        <option value="unbind_devices">{labels.unbind_devices}</option>
      </select></label>
        <label>Відбір<select value={mode} onChange={e=>setMode(e.target.value as Selection['kind'])}>
          <option value="students">За номерами або ID</option><option value="date">За датою</option>
        </select></label>
        {mode==='students' ? <label>Номери або ID<input value={identifiers} onChange={e=>setIdentifiers(e.target.value)}
          placeholder="0021, 0023, 0027–0030" maxLength={2000} required /></label> : <>
          <label>Поле дати<select value={dateField} onChange={e=>setDateField(e.target.value as DateField)}>
            <option value="purchase">Дата купівлі</option><option value="access_created">Дата створення доступу</option>
            <option value="device_connected">Дата підключення пристрою</option>
          </select></label>
          <label>Дата (Київ)<input type="date" value={date} onChange={e=>setDate(e.target.value)} required /></label>
        </>}
      <button className="button secondary" disabled={busy}>Попередній перегляд</button>
      </fieldset>
    </form>
    <p className="admin-hint">{action==='end_sessions'
      ? 'Пристрої залишаться довіреними. Користувачі зможуть увійти з них знову.'
      : 'Вибрані пристрої втратять доступ, а їхні довірені слоти звільняться.'}</p>
    {mode==='date' && dateField==='device_connected' &&
      <p className="admin-hint">Дія охоплює лише пристрої, підключені в обрану дату.</p>}
    {error && <p role="alert">{error}</p>}
    {result && <p role="status">Готово. Акаунтів змінено {result.affected_accounts}, пристроїв {result.affected_devices}.</p>}
    {review && <div className="admin-preview">
      <h3>Попередній перегляд</h3>
      <p>Знайдено записів {review.data.matched_accounts}, пристроїв {review.data.matched_devices}.</p>
      <p><strong>Буде змінено акаунтів {review.data.affected_accounts}, пристроїв {review.data.affected_devices}.</strong></p>
      {review.data.students.length>0 && <ul className="admin-preview-list">{review.data.students.map(item=><li key={item.number ?? item.account_id!}>
        <strong>{studentNumber(item.number)} · {item.full_name || item.email || 'Учень'}</strong>
        {item.full_name && item.email && <span>{item.email}</span>}
        {item.protected && <span>Ваш акаунт захищено</span>}
        {item.devices.length ? <ul>{item.devices.map(device=><li key={device.id}>
          {device.slot}. {device.label} · {device.affected ? 'Буде змінено' : 'Поза дією'}
          <span>Остання активність {adminDate(device.last_seen_at)}</span>
        </li>)}</ul> : <span>Довірених пристроїв немає</span>}
      </li>)}</ul>}
      {review.data.affected_devices>0 && <>
        {!confirmed ? <AdminConfirmation account={account} onConfirmed={()=>setConfirmed(true)} /> :
          <form className="admin-fields admin-final-confirm" onSubmit={execute}>
            <label>Причина<textarea value={reason} onChange={e=>setReason(e.target.value)} maxLength={500} required /></label>
            <AdminPhraseField expected={review.data.phrase} value={phrase} onChange={setPhrase} disabled={busy} />
            <button className="button danger" disabled={busy || phrase!==review.data.phrase || !reason.trim()}>
              {labels[review.operation.action]}
            </button>
          </form>}
      </>}
    </div>}
  </section>;
}
