import { useState } from 'react';
import { accountCall } from '../accountApi';
import { noticeLocation } from '../notifications';
import { SettingsSelect } from './SettingsSelect';

const initial = {category:'news',audience:'all',title:'',body:'',href:''};
type Draft = typeof initial;
const categories = {news:'Новини автошколи',materials:'Навчальні матеріали',update:'Оновлення застосунку',promotion:'Акції та пропозиції'};

export function AnnouncementForm({onPublished}:{onPublished:()=>void}) {
  const [open,setOpen]=useState(false);
  const [draft,setDraft]=useState(initial);
  const [preview,setPreview]=useState<{id:string;recipient_count:number}>();
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState('');
  const [notice,setNotice]=useState('');
  function change(key:keyof Draft,value:string) {
    setDraft(current=>({...current,[key]:value}));setPreview(undefined);setError('');setNotice('');
  }
  function content() {
    return {...draft,title:draft.title.trim(),body:draft.body.trim(),href:draft.href.trim()||null};
  }
  async function prepare() {
    if (busy) return;
    if (draft.href.trim()&&!noticeLocation(draft.href.trim())) {setError('Вкажіть внутрішній шлях або посилання HTTPS.');return;}
    setBusy(true);setError('');setNotice('');setPreview(undefined);
    try {
      const result=await accountCall<{recipient_count:number}>('/admin/announcements/preview','POST',content());
      setPreview({...result,id:crypto.randomUUID()});
    } catch (failure) {setError((failure as Error).message);}
    finally {setBusy(false);}
  }
  async function publish() {
    if (!preview||busy) return;
    setBusy(true);setError('');
    try {
      const result=await accountCall<{recipient_count:number}>('/admin/announcements','POST',{...content(),id:preview.id});
      setNotice('Оголошення опубліковано. Отримувачів: '+result.recipient_count);
      setDraft(initial);setPreview(undefined);setOpen(false);onPublished();
    } catch (failure) {setError((failure as Error).message);}
    finally {setBusy(false);}
  }
  return <section className="notification-announcement" aria-label="Оголошення автошколи">
    <button type="button" className="button secondary" aria-expanded={open}
      disabled={busy} onClick={()=>setOpen(!open)}>Створити оголошення</button>
    {notice&&<p role="status">{notice}</p>}
    {open&&<form className="settings-fields notification-form" onSubmit={event=>{event.preventDefault();void prepare();}}>
      <fieldset className="settings-fields" disabled={busy}>
        <label>Заголовок<input required minLength={3} maxLength={120} value={draft.title} onChange={event=>change('title',event.target.value)}/></label>
        <label>Текст<textarea required minLength={3} maxLength={1500} rows={4} value={draft.body} onChange={event=>change('body',event.target.value)}/></label>
        <label>Посилання<input maxLength={400} placeholder="#theory або https://…" value={draft.href} onChange={event=>change('href',event.target.value)}/></label>
        <div className="notification-form-columns">
          <SettingsSelect label="Категорія" value={draft.category} onChange={event=>change('category',event.target.value)}>
            {Object.entries(categories).map(([value,label])=><option key={value} value={value}>{label}</option>)}
          </SettingsSelect>
          <SettingsSelect label="Аудиторія" value={draft.audience} onChange={event=>change('audience',event.target.value)}>
            <option value="all">Усі</option><option value="basic">Базові</option><option value="pro">PRO</option>
          </SettingsSelect>
        </div>
      </fieldset>
      {error&&<p role="alert">{error}</p>}
      <div><button className="button secondary" disabled={busy}>Попередній перегляд</button></div>
      {preview&&<section className="notification-preview" aria-label="Попередній перегляд оголошення">
        <h2>{draft.title.trim()}</h2><p>{draft.body.trim()}</p>
        {draft.href.trim()&&<p className="cabinet-muted">{draft.href.trim()}</p>}
        <p>Отримувачів зі згодою на новини та акції: {preview.recipient_count}</p>
        <button type="button" className="button primary" disabled={busy} onClick={()=>void publish()}>Опублікувати</button>
      </section>}
    </form>}
  </section>;
}
