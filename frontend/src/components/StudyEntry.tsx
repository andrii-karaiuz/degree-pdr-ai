import {ClipboardList} from 'lucide-react';
import {MenuChevron,MenuIcon} from './MenuIcons';

export const pilotHistoryKey='pdrPilotEntry';

export function StudyEntry({href,offline=false}:{href:string;offline?:boolean}){
  return <div className="pilot-study-link"><a className="theory-home-row" href={href}
    aria-label={offline?'Автономне дослідження':'До дослідження'} onClick={event=>{
      if(href!=='#pilot'||event.button!==0||event.ctrlKey||event.metaKey||event.shiftKey||event.altKey)return;
      event.preventDefault();
      history.pushState({[pilotHistoryKey]:true},'',href);
      window.dispatchEvent(new PopStateEvent('popstate'));
    }}>
    <MenuIcon icon={ClipboardList}/><span><strong>Дослідження навчання</strong>
    <small>{offline?'Завдання, доступні на телефоні':'Анкета й навчальні завдання'}</small></span><MenuChevron/>
  </a></div>;
}
