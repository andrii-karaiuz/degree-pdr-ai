import {Bell,IdCard,ListFilter,MessagesSquare,Settings2,Trophy} from 'lucide-react';
import {MenuChevron} from './MenuIcons';

export const cabinetPages=[['leaderboard','Топ користувачів',Trophy],['categories','Категорії',ListFilter],
  ['profile','Особисті дані',IdCard],['settings','Налаштування',Settings2],['forum','Форум',MessagesSquare]] as const;
const cabinetMenu=[...cabinetPages,['inbox','Сповіщення',Bell]] as const;
export type CabinetSection=(typeof cabinetMenu)[number][0];

export function CabinetMenu({hidden,authenticated,onSelect}:{hidden?:boolean;authenticated?:boolean;onSelect:(section:CabinetSection)=>void}){
  return <nav hidden={hidden} className="cabinet-menu" aria-label="Розділи кабінету">
    {cabinetMenu.filter(([key])=>authenticated||(key!=='forum'&&key!=='inbox')).map(([key,label,Icon])=>
      <button key={key} type="button" className="cabinet-menu-card" onClick={()=>onSelect(key)}>
        <span className="format-icon red"><Icon size={22} aria-hidden="true"/></span><strong>{label}</strong><MenuChevron/>
      </button>)}
  </nav>;
}
