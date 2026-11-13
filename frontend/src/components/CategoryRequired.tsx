import { ArrowLeft, ListFilter } from 'lucide-react';

export function CategoryRequired({ onChoose, onBack }: { onChoose: () => void; onBack: () => void }) {
  return <section className="category-required" data-screen="category-required"><button className="back-link" onClick={onBack}><ArrowLeft size={16} /> Назад</button><div className="category-required-card"><span className="format-icon red"><ListFilter size={28} /></span><h1>Оберіть категорію</h1><p>Щоб почати тренування, оберіть одну або кілька категорій водійських прав. Ми додамо спільні питання та відповідні категорійні теми.</p><button className="button primary full" onClick={onChoose}>Перейти до вибору категорії</button></div></section>;
}
