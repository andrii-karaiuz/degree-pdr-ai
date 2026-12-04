import { useEffect, useId, useRef, useState } from 'react';
import { Check, Flag } from 'lucide-react';
import { accountCall } from '../accountApi';
import { Notice } from './Shared';

export const problemCategories={
  question:{answer:'Неправильна відповідь',explanation:'Пояснення',wording:'Формулювання запитання',
    image:'Зображення запитання',other_question:'Інша проблема із запитанням'},
  theory:{rule_text:'Неточність у ПДР',illustration:'Ілюстрація ПДР',layout:'Верстка теорії',
    broken_link:'Неробоче посилання',other_theory:'Інше в теорії'},
  video:{timecode:'Неправильний таймкод',wrong_fragment:'Фрагмент не за темою',playback:'Відео не відкривається',
    other_video:'Інше у відео'},
  application:{control:'Кнопка або функція',display:'Відображення',progress:'Збереження прогресу',
    other_technical:'Інша технічна проблема'},
};
type ProblemContext=
  |{kind:'question';question_id:number;run_id:string}
  |{kind:'theory';block_id:number}
  |{kind:'video';video_id:number;start:number}
  |{kind:'application';page:'tests'|'theory'|'exam'|'cabinet'|'notifications'};

export function ProblemReportButton({context,onOpenChange}:{context:ProblemContext|(()=>ProblemContext);onOpenChange?:(open:boolean)=>void}){
  const dialog=useRef<HTMLDialogElement>(null);
  const heading=useId();
  const [draft,setDraft]=useState<{context:ProblemContext;id:string}>();
  const [category,setCategory]=useState('');
  const [description,setDescription]=useState('');
  const [sending,setSending]=useState(false);
  const [error,setError]=useState('');
  const [sent,setSent]=useState<number>(0);
  useEffect(()=>{
    if(draft&&!dialog.current?.open)dialog.current?.showModal();
  },[draft]);
  useEffect(()=>{
    if(!sent)return;
    const timer=window.setTimeout(()=>setSent(0),4000);
    return()=>window.clearTimeout(timer);
  },[sent]);
  function open(){
    setError('');setCategory('');setDescription('');setSent(0);
    setDraft({context:typeof context==='function'?context():context,id:crypto.randomUUID()});
    onOpenChange?.(true);
  }
  function close(){
    dialog.current?.close();setDraft(undefined);onOpenChange?.(false);
  }
  async function submit(){
    if(!draft||sending||!category||description.trim().length<10)return;
    setSending(true);setError('');
    try{
      await accountCall('/problem-reports','POST',{request_id:draft.id,context:draft.context,category,
        description:description.trim()});
      close();setSent(count=>count+1);
    }catch(e){setError((e as Error).message);}
    finally{setSending(false);}
  }
  return <>
    <button type="button" className="text-button problem-report-trigger" onClick={open}>
      <Flag size={14} aria-hidden="true"/> Повідомити про проблему
    </button>
    {draft&&<dialog ref={dialog} className="confirm-dialog settings-dialog quality-dialog" aria-labelledby={heading}
      onCancel={event=>{event.preventDefault();if(!sending)close();}}>
      <h2 id={heading}>Повідомити про проблему</h2>
      <form className="account-fields" onSubmit={event=>{event.preventDefault();void submit();}}>
        <label>Тип проблеми<select required value={category} disabled={sending} onChange={event=>setCategory(event.target.value)}>
          <option value="">Оберіть тип</option>
          {Object.entries(problemCategories[draft.context.kind]).map(([key,label])=><option value={key} key={key}>{label}</option>)}
        </select></label>
        <label>Опис проблеми<textarea required minLength={10} maxLength={2000} rows={4} value={description}
          disabled={sending} onChange={event=>setDescription(event.target.value)}/></label>
        <small>Від 10 до 2 000 символів. Не вказуйте паролі, коди або інші приватні дані.</small>
        {error&&<Notice>{error}</Notice>}
        <div className="dialog-actions">
          <button type="button" className="button secondary" disabled={sending} onClick={close}>Скасувати</button>
          <button className="button primary" disabled={sending||!category||description.trim().length<10}>
            {sending?'Надсилаємо…':'Надіслати'}</button>
        </div>
      </form>
    </dialog>}
    <div aria-live="polite" aria-atomic="true" className="success-toast-region">
      {!!sent&&<div className="settings-success success-toast"><Check size={18} aria-hidden="true"/>
        Дякуємо! Повідомлення надіслано</div>}
    </div>
  </>;
}
