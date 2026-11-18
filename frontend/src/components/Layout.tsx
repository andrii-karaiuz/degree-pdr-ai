import { BookOpen, ClipboardCheck, ListChecks, Settings2 } from 'lucide-react';
import type { ReactNode } from 'react';

export type Tab = 'Тести' | 'Теорія' | 'Іспит' | 'Параметри';
const tabs = [{ name: 'Тести', icon: ListChecks }, { name: 'Теорія', icon: BookOpen }, { name: 'Іспит', icon: ClipboardCheck }, { name: 'Параметри', icon: Settings2 }] as const;

export function Layout({ tab, onTab, onHome, children, inert = false, title }: { tab: Tab; onTab: (tab: Tab) => void; onHome: () => void; children: ReactNode; inert?: boolean; title?: string }) {
  return <div className="app-shell" inert={inert}>
    <a className="skip-link" href="#main-content" onClick={event=>{event.preventDefault();document.getElementById('main-content')?.focus();}}>Перейти до вмісту</a>
    <header className="app-header"><div className="header-inner"><button type="button" className="header-brand" onClick={onHome} aria-label="На головний екран «Тести»"><img className="header-logo" src="/brand/logo.png" alt="Логотип Корпорації Автошкіл" width="48" height="48" /><span className="header-brand-copy"><span className="header-brand-title">Тести ПДР України</span><span className="header-brand-subtitle">Корпорація Автошкіл</span></span></button><span className="header-credit">by karaiuz</span></div></header>
    <div className="workspace"><main id="main-content" className="main-content" tabIndex={-1} aria-label={title || tab}>{children}</main></div>
    <nav className="bottom-nav" aria-label="Головна навігація"><div className="bottom-nav-inner">{tabs.map(({ name, icon: Icon }) => <button key={name} className={`bottom-tab${tab === name ? ' active' : ''}`} aria-current={tab === name ? 'page' : undefined} onClick={() => onTab(name)}><span className="tab-icon"><Icon size={23} strokeWidth={tab === name ? 2.3 : 1.8} aria-hidden="true" /></span><span>{name}</span></button>)}</div></nav>
  </div>;
}
