import { BookOpen, ClipboardCheck, ListChecks, Settings2 } from 'lucide-react';
import type { ReactNode } from 'react';

export type Tab = 'Тести' | 'Теорія' | 'Іспит' | 'Параметри';
const tabs = [{ name: 'Тести', icon: ListChecks }, { name: 'Теорія', icon: BookOpen }, { name: 'Іспит', icon: ClipboardCheck }, { name: 'Параметри', icon: Settings2 }] as const;

export function Layout({ tab, onTab, children, inert = false, title }: { tab: Tab; onTab: (tab: Tab) => void; children: ReactNode; inert?: boolean; title?: string }) {
  return <div className="app-shell" inert={inert}>
    <a className="skip-link" href="#main-content">Перейти до вмісту</a>
    <header className="app-header"><div className="header-inner"><div><span className="header-kicker">ПДР УКРАЇНИ</span><div className="header-title">{title || tab.toLocaleUpperCase('uk-UA')}</div></div><span className="header-description">Тести від Корпорації Автошкіл</span></div></header>
    <div className="workspace"><main id="main-content" className="main-content">{children}</main></div>
    <nav className="bottom-nav" aria-label="Головна навігація"><div className="bottom-nav-inner">{tabs.map(({ name, icon: Icon }) => <button key={name} className={`bottom-tab${tab === name ? ' active' : ''}`} aria-current={tab === name ? 'page' : undefined} onClick={() => onTab(name)}><span className="tab-icon"><Icon size={23} strokeWidth={tab === name ? 2.3 : 1.8} aria-hidden="true" /></span><span>{name}</span></button>)}</div></nav>
  </div>;
}
