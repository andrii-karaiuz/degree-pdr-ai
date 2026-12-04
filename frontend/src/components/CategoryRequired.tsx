import { ArrowLeft, ListFilter } from 'lucide-react';

export function CategoryRequired({ onChoose, onBack }: { onChoose: () => void; onBack: () => void }) {
  return <section className="category-required" data-screen="category-required"><button className="back-link" onClick={onBack}><ArrowLeft size={16} /> Назад</button><div className="category-required-card"><span className="format-icon red"><ListFilter size={28} /></span><h1>Оберіть категорію</h1><p>Оберіть категорії для тренування.</p><button className="button primary full" onClick={onChoose}>Кабінет → Категорії</button></div></section>;
}
