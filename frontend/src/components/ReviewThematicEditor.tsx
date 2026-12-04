import { useEffect, useState } from 'react';
import type { AccountAccess } from '../api';
import { accountCall } from '../accountApi';
import { AdminConfirmation } from './AdminConfirmation';
import { Notice } from './Shared';
import { ReviewThematicMaterial, type ThematicMaterial } from './ReviewThematicMaterial';

type Status='draft'|'approved';
type Action='save_draft'|'approve'|'return_to_draft';
type Content=Omit<ThematicMaterial,'sections'|'sources'>&{
  sections:{key:string;heading:string;text:string;detail:string}[];
  sources:{title:string;url:string;locator:string}[];
  questions:{id:number;source_key:string;ordinal:number;rationale:string;source:string}[];
  origin:string;
  note:string;
};
type Material={
  slug:string;domain:string;revision:number;status:Status;content:Content;current_question_ids:number[];
  history:{revision:number;status:Status;reason:string;created_at:string;editor:string|null}[];
};
const labels={draft:'Чернетка',approved:'Затверджено'};

export function ReviewThematicEditor({account,onAccount,onQuestion}:{
  account:AccountAccess;onAccount:(account:AccountAccess)=>void;onQuestion:(id:number)=>void;
}){
  const [materials,setMaterials]=useState<Material[]>();
  const [refresh,setRefresh]=useState(0);
  const [error,setError]=useState('');
  useEffect(()=>{
    let active=true;
    void accountCall<{materials:Material[]}>('/review/mapping/thematic')
      .then(result=>{if(active){setMaterials(result.materials);setError('');}})
      .catch(failure=>{if(active)setError((failure as Error).message);});
    return()=>{active=false;};
  },[refresh]);
  return <div className="review-thematic-editor">
    {error?<Notice retry={()=>setRefresh(value=>value+1)}>{error}</Notice>:
      materials?.length?materials.map(material=><MaterialEditor key={material.slug} material={material}
        account={account} onAccount={onAccount} onQuestion={onQuestion} onSaved={()=>setRefresh(value=>value+1)}/>):
        <p className="admin-empty">{materials?'Тематичних матеріалів ще немає.':'Завантажуємо матеріали…'}</p>}
  </div>;
}

function MaterialEditor({material,account,onAccount,onQuestion,onSaved}:{
  material:Material;account:AccountAccess;onAccount:(account:AccountAccess)=>void;
  onQuestion:(id:number)=>void;onSaved:()=>void;
}){
  const [editing,setEditing]=useState<Content>();
  const [reason,setReason]=useState('');
  const [checked,setChecked]=useState(false);
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState('');
  const [notice,setNotice]=useState('');
  const {content,status,revision}=material;
  const stale=material.current_question_ids.length!==content.questions.length;

  async function save(action:Action){
    const {title,objective,sections}=editing??content;
    setBusy(true);setError('');setNotice('');
    try{
      await accountCall('/review/mapping/thematic/'+material.slug,'PUT',{
        revision,action,title,objective,sections,reason,content_checked:checked,
      });
      setEditing(undefined);setReason('');setChecked(false);
      setNotice('Редакційне рішення збережено');
      onSaved();
    }catch(failure){setError((failure as Error).message);}
    finally{setBusy(false);}
  }

  return <details className="review-mapping-subsection">
    <summary>{content.title} · {labels[status]}</summary>
    <p className="cabinet-muted">{material.domain==='technical'?'Будова автомобіля':material.domain} · Версія {revision}</p>
    <p>{content.origin}</p>
    <ReviewThematicMaterial material={content}/>
    <p className="cabinet-muted">{content.note}</p>
    <ul className="review-thematic-evidence">{content.sources.map(source=><li key={source.url}>{source.locator}</li>)}</ul>
    <details className="review-mapping-subsection">
      <summary>Відповідності запитань ({content.questions.length})</summary>
      <ul className="admin-moderation-list review-mapping-queue">
        {content.questions.map(question=><li key={question.id}>
          <button type="button" className="text-button" onClick={()=>onQuestion(question.id)}>
            № {question.source_key} · ID {question.id}
          </button>
          <p>{question.rationale}</p>
          <small>{question.source} · Ключ {question.ordinal}
            {!material.current_question_ids.includes(question.id)&&' · Вміст запитання змінився'}</small>
        </li>)}
      </ul>
    </details>
    <details className="review-mapping-subsection">
      <summary>Історія редакційних рішень</summary>
      <ul className="review-thematic-evidence">{material.history.map(item=><li key={item.revision}>
        <strong>Версія {item.revision} · {labels[item.status]}</strong>
        <p>{item.reason}</p>
        <small>{new Date(item.created_at).toLocaleString('uk-UA')} · {item.editor??'Початкова підготовка'}</small>
      </li>)}</ul>
    </details>
    {stale&&<Notice>Є змінені запитання. Перед затвердженням потрібна повторна звірка.</Notice>}
    {editing?<div className="admin-fields review-thematic-form">
      <label>Назва<input maxLength={180} value={editing.title} onChange={event=>setEditing({...editing,title:event.target.value})}/></label>
      <label>Навчальна мета<input maxLength={180} value={editing.objective} onChange={event=>setEditing({...editing,objective:event.target.value})}/></label>
      {editing.sections.map((section,index)=><div key={section.key}>
        {(['heading','text','detail'] as const).map(field=><label key={field}>
          {field==='heading'?'Назва поняття':field==='text'?'Навчальний текст':'Уточнення для повторення'}
          <textarea rows={field==='heading'?1:3} maxLength={field==='heading'?180:750} value={section[field]}
            onChange={event=>setEditing({...editing,sections:editing.sections.map((item,position)=>
              position===index?{...item,[field]:event.target.value}:item)})}/>
        </label>)}
      </div>)}
      <button type="button" className="text-button" onClick={()=>setEditing(undefined)}>Скасувати редагування</button>
    </div>:<button type="button" className="text-button" onClick={()=>{setEditing(content);setChecked(false);}}>Редагувати матеріал</button>}
    <div className="admin-fields review-thematic-form">
      <label>Обґрунтування рішення<textarea rows={2} maxLength={1500} value={reason} onChange={event=>setReason(event.target.value)}/></label>
      {!editing&&status==='draft'&&<label className="review-mapping-attest">
        <input type="checkbox" value="checked" checked={checked} onChange={event=>setChecked(event.target.checked)}/>
        <span>Звірено джерела, текст і всі пов’язані запитання з їхніми офіційними ключами.</span>
      </label>}
      <div className="admin-actions">
        <button type="button" className="button primary" disabled={busy||!account.recent_confirmation||
          reason.trim().length<12||(!editing&&status==='draft'&&(!checked||stale))}
          onClick={()=>void save(editing?'save_draft':status==='draft'?'approve':'return_to_draft')}>
          {editing?'Зберегти чернетку':status==='draft'?'Затвердити для повторення':'Повернути на перевірку'}
        </button>
      </div>
    </div>
    {!account.recent_confirmation&&<AdminConfirmation account={account} onConfirmed={onAccount}/>}
    {error&&<Notice>{error}</Notice>}{notice&&<p role="status">{notice}</p>}
  </details>;
}
