import { BookOpen, ClipboardCheck, ListChecks, UserRound } from 'lucide-react';
import type { ReactNode } from 'react';
import { ProgressAvatar } from './ProgressAvatar';
import { NotificationBell } from './Notifications';
import type { Notifications } from './Notifications';

export type Tab = 'Тести' | 'Теорія' | 'Іспит' | 'Параметри';
export type TestProgress={answered:number;total:number};
const tabs = [{ name: 'Тести', icon: ListChecks }, { name: 'Теорія', icon: BookOpen }, { name: 'Іспит', icon: ClipboardCheck }, { name: 'Параметри', label:'Кабінет', icon: UserRound }] as const;

export function Layout({ tab, onTab, onHome, onAccount, authenticated = false, login, firstName, lastName, progress, testProgress, children, inert = false, title, notifications,focusMode=false }: { tab: Tab | 'Адмінпанель' | 'Сповіщення'; onTab: (tab: Tab) => void; onHome: () => void; onAccount: () => void; authenticated?: boolean; login?: string | null;firstName?:string;lastName?:string; progress?: number;testProgress?:TestProgress; children: ReactNode; inert?: boolean; title?: string; notifications?:Notifications;focusMode?:boolean }) {
  const active=testProgress&&testProgress.total>0?testProgress:undefined;
  return <div className={`app-shell${focusMode?' app-shell-focused':''}`} inert={inert}>
    <a className="skip-link" href="#main-content" onClick={event=>{event.preventDefault();document.getElementById('main-content')?.focus();}}>Перейти до вмісту</a>
    <header className="app-header"><div className="header-inner"><button type="button" className="header-brand" onClick={onHome} disabled={focusMode} aria-label="На головний екран «Тести»"><img className="header-logo" src="/brand/steering-wheel.svg" alt="Логотип Корпорації Автошкіл" width="48" height="48" /><span className="header-brand-copy"><span className="header-brand-title">Тести ПДР України</span><span className="header-brand-subtitle">Корпорація Автошкіл</span></span></button><div className="header-actions"><span className="header-credit">by karaiuz</span>{!focusMode&&authenticated&&notifications&&<NotificationBell notices={notifications}/>}<button type="button" className="header-account" disabled={focusMode} onClick={onAccount}
      aria-label={authenticated ? progress===undefined ? 'Кабінет' : `Кабінет. Прогрес за темами: ${progress}%` : 'Увійти'}
      title={authenticated ? progress===undefined ? 'Кабінет' : `Кабінет · Прогрес за темами: ${progress}%` : 'Увійти'}>
      <ProgressAvatar login={login} firstName={firstName} lastName={lastName} progress={progress} authenticated={authenticated} />
    </button></div></div>
    <div className="header-line" role={active?'progressbar':undefined} aria-hidden={active?undefined:true}
      aria-label={active?'Прогрес тесту':undefined} aria-valuemin={active?0:undefined}
      aria-valuenow={active?.answered} aria-valuemax={active?.total}
      aria-valuetext={active?`${active.answered} із ${active.total}`:undefined}>
      <span style={active?{width:`${active.answered/active.total*100}%`}:undefined}/>
    </div></header>
    <div className="workspace"><main id="main-content" className="main-content" tabIndex={-1} aria-label={title || tab}>{children}</main></div>
    {!focusMode&&<nav className="bottom-nav" aria-label="Головна навігація"><div className="bottom-nav-inner">{tabs.map(item => <button key={item.name} className={`bottom-tab${tab === item.name ? ' active' : ''}`} aria-current={tab === item.name ? 'page' : undefined} onClick={() => onTab(item.name)}><span className="tab-icon"><item.icon size={23} strokeWidth={tab === item.name ? 2.3 : 1.8} aria-hidden="true" /></span><span>{'label' in item?item.label:item.name}</span></button>)}</div></nav>}
  </div>;
}
