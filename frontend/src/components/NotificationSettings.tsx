import { useEffect, useState } from 'react';
import { accountCall } from '../accountApi';
import type { NoticePreferences, NoticeSettings } from '../notifications';
import { Loading, Notice } from './Shared';

export function NotificationSettings() {
  const [draft,setDraft]=useState<NoticeSettings>();
  const [error,setError]=useState('');
  const [status,setStatus]=useState('');
  const [retry,setRetry]=useState(0);
  const [busy,setBusy]=useState(false);
  useEffect(()=>{
    let current=true;
    setError('');
    void accountCall<NoticePreferences>('/notification-settings').then(value=>{
      if(current)setDraft(value.settings);
    }).catch(failure=>{if(current)setError(failure.message);});
    return ()=>{current=false;};
  },[retry]);
  function change<K extends keyof NoticeSettings>(key:K,value:NoticeSettings[K]) {
    setDraft(current=>current&&({...current,[key]:value}));setStatus('');setError('');
  }
  async function save() {
    if (!draft||busy) return;
    const {timezone: _timezone,...changes}=draft;
    setBusy(true);setError('');setStatus('');
    try {
      const updated=await accountCall<NoticePreferences>('/notification-settings','PATCH',changes);
      setDraft(updated.settings);setStatus('Налаштування збережено.');
    } catch (failure) {setError((failure as Error).message);}
    finally {setBusy(false);}
  }
  if (!draft) return error?<Notice retry={()=>setRetry(value=>value+1)}>{error}</Notice>:<Loading text="Завантажуємо налаштування…"/>;
  const toggles=[['forum_replies','Відповіді форуму'],['achievements','Досягнення'],['news','Новини та акції']] as const;
  return <form className="settings-section cabinet-settings notification-settings" onSubmit={event=>{event.preventDefault();void save();}}>
    <fieldset className="settings-fields notification-form" disabled={busy}>
      <label className="settings-toggle"><span>Нагадування про навчання</span>
        <input type="checkbox" checked={draft.reminders} onChange={event=>change('reminders',event.target.checked)}/></label>
      <label>Час нагадування
        <input type="time" required min="08:00" max="21:00" step="60" disabled={!draft.reminders} value={draft.reminder_time}
          onChange={event=>change('reminder_time',event.target.value)}/>
      </label>
      <p className="cabinet-muted">Укажіть час від 08:00 до 21:00. Часовий пояс — {draft.timezone==='Europe/Kyiv'?'Київ':draft.timezone}.</p>
      {toggles.map(([key,text])=><label key={key} className="settings-toggle"><span>{text}</span>
        <input type="checkbox" checked={draft[key]} onChange={event=>change(key,event.target.checked)}/></label>)}
      <p className="cabinet-muted">Важливі повідомлення безпеки завжди доступні в застосунку.</p>
    </fieldset>
    {error&&<Notice>{error}</Notice>}{status&&<p role="status">{status}</p>}
    <button type="submit" className="button primary" disabled={busy}>Зберегти</button>
  </form>;
}
