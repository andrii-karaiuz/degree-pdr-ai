import { ArrowRight, BookOpen, ClipboardCheck, Settings2 } from 'lucide-react';
import type { Tab } from './Layout';

export function Placeholder({ tab, onTests }: { tab: Exclude<Tab, 'Тести'>; onTests: () => void }) {
  const content = { Теорія: { icon: BookOpen, heading: 'Правила, які стають зрозумілими', text: 'Тут з’являться навчальні матеріали за темами та пояснення дорожніх ситуацій.' }, Іспит: { icon: ClipboardCheck, heading: 'Готуйтеся до наступного етапу', text: 'Тут буде режим пробного іспиту. А поки можна відпрацювати запитання за темами.' }, Параметри: { icon: Settings2, heading: 'Навчання у вашому ритмі', text: 'Тут з’являться налаштування навчання та відображення застосунку.' } }[tab];
  const Icon = content.icon;
  return <section className="placeholder-page"><div className="eyebrow">НАВЧАЛЬНИЙ ПРОСТІР</div><h1>{tab}</h1><div className="placeholder-card"><span className="placeholder-icon"><Icon size={38} strokeWidth={1.5} /></span><span className="coming-tag">У розробці</span><h2>{content.heading}</h2><p>{content.text}</p><button className="button primary" onClick={onTests}>До тренування <ArrowRight size={17} /></button></div>{tab === 'Параметри' && <p className="developer-credit">Розроблено karaiuz</p>}</section>;
}
