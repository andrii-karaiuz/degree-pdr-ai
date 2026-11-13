import { ArrowLeft, ChevronRight, ListFilter } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { fetchCategories } from '../api';
import { CATEGORY_CODES } from '../types';
import type { CategoryCode, CategorySummary } from '../types';
import { Notice } from './Shared';
import { questionWord, topicWord } from '../labels';

export function CategorySettings({ selected, onSave, storageWarning, initialEditing = false, onBack }: { selected: CategoryCode[]; onSave: (categories: CategoryCode[]) => void; storageWarning: string; initialEditing?: boolean; onBack?: () => void }) {
  const [editing, setEditing] = useState(initialEditing);
  const lastSelection = useRef(selected);
  const [draft, setDraft] = useState(selected);
  const [summary, setSummary] = useState<CategorySummary[]>([]);
  const [error, setError] = useState(''); const [retry, setRetry] = useState(0);
  useEffect(() => {
    const controller = new AbortController(); setError('');
    fetchCategories(controller.signal).then(data => { if (!controller.signal.aborted) setSummary(data); }).catch(() => { if (!controller.signal.aborted) setError('Не вдалося завантажити кількості. Вибір категорій залишається доступним.'); });
    return () => controller.abort();
  }, [retry]);
  useEffect(() => { if (lastSelection.current !== selected) { setDraft(selected); setEditing(false); lastSelection.current = selected; } }, [selected]);
  useEffect(() => { window.scrollTo({ top: 0, behavior: 'auto' }); }, [editing]);
  const label = selected.length ? selected.join(', ') : 'Категорії ще не вибрано';
  return <section className="category-settings placeholder-page">
    {editing ? <>
      <button className="back-link" onClick={() => onBack ? onBack() : setEditing(false)}><ArrowLeft size={16} /> Назад</button>
      <h1>Вибір категорії</h1><p className="lead">Оберіть одну або кілька категорій. Спільні питання додаються автоматично, повтори не дублюються.</p>
      <fieldset className="category-choices"><legend className="visually-hidden">Категорії водійських прав</legend>{CATEGORY_CODES.map(code => {
        const stats = summary.find(s => s.code === code);
        return <label key={code} className={`category-choice${draft.includes(code) ? ' selected' : ''}`}><span className="category-code">{code}</span><span className="category-detail"><strong>Категорія {code}</strong><small>{stats ? `${stats.topic_count} ${topicWord(stats.topic_count)} · ${stats.question_count.toLocaleString('uk-UA')} ${questionWord(stats.question_count)}` : error ? 'Кількість поки недоступна' : 'Кількість завантажується з сервера'}</small></span><input type="checkbox" aria-label={`Категорія ${code}`} checked={draft.includes(code)} onChange={e => setDraft(previous => e.target.checked ? CATEGORY_CODES.filter(c => previous.includes(c) || c === code) : previous.filter(c => c !== code))} /></label>;
      })}</fieldset>
      <div className="category-quick-actions"><button className="text-button" onClick={() => setDraft([...CATEGORY_CODES])}>Обрати всі</button><button className="text-button" onClick={() => setDraft([])}>Скасувати вибір усіх</button></div>
      <p className="category-note">{draft.length ? `Вибрано: ${draft.join(', ')}. Кількості біля категорій наведені для кожної окремо; спільна частина в об’єднаному тесті враховується один раз.` : 'Для початку тренування потрібно обрати хоча б одну категорію.'}</p>
      <div className="category-actions"><button className="button secondary" onClick={() => onBack ? onBack() : setEditing(false)}>Скасувати</button><button className="button primary" onClick={() => onSave(draft)}>Зберегти вибір</button></div>
    </> : <><div className="eyebrow">НАВЧАННЯ У ВАШОМУ РИТМІ</div><h1>Параметри</h1><button className="settings-category-row" onClick={() => { setDraft(selected); setEditing(true); }}><span className="format-icon red"><ListFilter size={24} /></span><span><strong>Вибір категорії</strong><small>{label}</small></span><ChevronRight size={20} /></button><p className="category-note">Вибір зберігається на цьому пристрої. Категорії з причепом обираються окремо.</p></>}
    {error && <Notice retry={() => setRetry(n => n + 1)}>{error}</Notice>}
    {storageWarning && <Notice>{storageWarning}</Notice>}
    <p className="developer-credit">Розроблено karaiuz</p>
  </section>;
}
