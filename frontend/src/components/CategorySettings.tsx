import { ArrowLeft, ChevronRight, ListFilter } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { CATEGORY_CODES } from '../types';
import type { CategoryCode } from '../types';
import { Notice } from './Shared';


export function CategorySettings({ selected, onSave, storageWarning, initialEditing = false, onBack }: { selected: CategoryCode[]; onSave: (categories: CategoryCode[]) => void; storageWarning: string; initialEditing?: boolean; onBack?: () => void }) {
  const [editing, setEditing] = useState(initialEditing);
  const lastSelection = useRef(selected);
  const [draft, setDraft] = useState(selected);
  const allCheckbox = useRef<HTMLInputElement>(null);
  const allSelected = CATEGORY_CODES.every(code => draft.includes(code));
  const someSelected = !allSelected && CATEGORY_CODES.some(code => draft.includes(code));
  useEffect(() => { if (lastSelection.current !== selected) { setDraft(selected); lastSelection.current = selected; } }, [selected]);
  useEffect(() => { window.scrollTo({ top: 0, behavior: 'auto' }); }, [editing]);
  useEffect(() => { if (allCheckbox.current) allCheckbox.current.indeterminate = someSelected; }, [someSelected, editing]);
  const label = selected.length ? selected.join(', ') : 'Категорії ще не вибрано';
  return <section className="category-settings placeholder-page">
    {editing ? <>
      <button className="back-link" onClick={() => onBack ? onBack() : setEditing(false)}><ArrowLeft size={16} /> Назад</button>
      <div className="category-heading"><h1>Вибір категорії</h1><label className="category-select-all" title={allSelected ? 'Скасувати вибір усіх' : 'Обрати всі категорії'}><span className="visually-hidden">{allSelected ? 'Скасувати вибір усіх' : 'Обрати всі категорії'}</span><input ref={allCheckbox} type="checkbox" checked={allSelected} onChange={() => setDraft(allSelected ? [] : [...CATEGORY_CODES])} /></label></div><p className="lead">Оберіть категорії.</p>
      <div className="category-groups">{([
        ['Мотоцикли',['A1','A']],['Легкові автомобілі',['B1','B','BE']],['Вантажівки',['C1','C','C1E','CE']],['Автобуси',['D1','D','D1E','DE']],['Трамваї та тролейбуси',['T']]
      ] as [string,CategoryCode[]][]).map(([title,codes])=><fieldset key={title} className="category-group"><legend>{title}</legend><div>{codes.map(code=><label key={code} className={`category-chip${draft.includes(code)?' selected':''}`}><input type="checkbox" aria-label={`Категорія ${code}`} checked={draft.includes(code)} onChange={e=>setDraft(previous=>e.target.checked?CATEGORY_CODES.filter(c=>previous.includes(c)||c===code):previous.filter(c=>c!==code))}/><span>{code}</span></label>)}</div></fieldset>)}</div>
      <p className="category-note">{draft.length?`Вибрано: ${draft.join(', ')}`:'Оберіть хоча б одну категорію для тренування.'}</p>
      <div className="category-actions"><button className="button secondary" onClick={() => onBack ? onBack() : setEditing(false)}>Скасувати</button><button className="button primary" onClick={() => onSave(draft)}>Зберегти вибір</button></div>
    </> : <><h1>Параметри</h1><button className="settings-category-row" onClick={() => { setDraft(selected); setEditing(true); }}><span className="format-icon red"><ListFilter size={24} /></span><span><strong>Вибір категорії</strong><small>{label}</small></span><ChevronRight size={20} /></button><p className="category-note">Вибір зберігається на цьому пристрої. Категорії з причепом обираються окремо.</p></>}
    {storageWarning && <Notice>{storageWarning}</Notice>}

  </section>;
}
