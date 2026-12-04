import { useEffect, useId, useState } from 'react';
import { Trophy } from 'lucide-react';
import { request } from '../api';
import type { AccountAccess, LeaderboardMode } from '../api';
import { accountCall } from '../accountApi';
import { Loading, Notice } from './Shared';
import { SettingsSelect } from './SettingsSelect';

interface Leader {position:number;display_name:string;answered_unique:number;points:number}
const changed = 'pdr:leaderboard-changed';

export function refreshLeaderboard() {
  window.dispatchEvent(new Event(changed));
  if(typeof BroadcastChannel!=='undefined'){
    const channel=new BroadcastChannel(changed);channel.postMessage('refresh');channel.close();
  }
}

export function UserLeaderboard({revision=0}:{revision?:number}) {
  const [items,setItems]=useState<Leader[]>();
  const [error,setError]=useState('');
  const [retry,setRetry]=useState(0);
  useEffect(()=>{
    const controller=new AbortController();
    let sequence=0;
    async function load(){
      const current=++sequence;
      try {
        const data=await request<{items:Leader[]}>('/api/account/leaderboard',{signal:controller.signal,cache:'no-store'});
        if(!controller.signal.aborted&&current===sequence){setItems(data.items);setError('');}
      } catch(e){if(!controller.signal.aborted&&current===sequence){setItems(undefined);setError((e as Error).message);}}
    }
    void load();
    const refresh=()=>{void load();};
    const visible=()=>{if(document.visibilityState==='visible')refresh();};
    const timer=window.setInterval(()=>{if(document.visibilityState==='visible')refresh();},30000);
    window.addEventListener('focus',refresh);window.addEventListener(changed,refresh);
    document.addEventListener('visibilitychange',visible);
    const channel=typeof BroadcastChannel!=='undefined'?new BroadcastChannel(changed):null;
    if(channel)channel.onmessage=refresh;
    return()=>{controller.abort();window.clearInterval(timer);window.removeEventListener('focus',refresh);
      window.removeEventListener(changed,refresh);document.removeEventListener('visibilitychange',visible);channel?.close();};
  },[revision,retry]);
  return <section className="settings-section user-leaderboard" aria-labelledby="leaderboard-heading">
    <h2 id="leaderboard-heading"><Trophy size={20} aria-hidden="true"/> Топ користувачів</h2>
    <p className="cabinet-muted">+1 за унікальне запитання, +5 за перше ідеальне повне проходження теми, +3 за кожен успішний іспит. За однакових балів вище раніше зареєстрований учасник.</p>
    {error?<Notice retry={()=>setRetry(n=>n+1)}>{error}</Notice>:!items?<Loading text="Завантажуємо рейтинг…"/>:items.length?
      <div className="leaderboard-table"><table><caption className="sr-only">Публічний рейтинг навчання</caption>
        <thead><tr><th scope="col">Місце</th><th scope="col">Учасник</th><th scope="col">Балів</th></tr></thead>
        <tbody>{items.map(item=><tr key={item.position}><td><span className={item.position<=3?'leaderboard-medal':''}>{item.position}</span></td>
          <th scope="row">{item.display_name}</th><td>{item.points.toLocaleString('uk-UA')}</td></tr>)}</tbody>
      </table></div>:<p className="leaderboard-empty">Поки немає учасників із пройденими запитаннями. Тут з’являться їхні навчальні результати.</p>}
  </section>;
}

const visibilityOptions = [
  ['name','Ім’я та прізвище'],
  ['nickname','Псевдонім'],
  ['hidden','Не показувати мене'],
] as const;

export function LeaderboardVisibility({account,onChanged}:{account:AccountAccess;onChanged:(value:AccountAccess)=>void}) {
  const helpId=useId();
  const [busy,setBusy]=useState(false),[error,setError]=useState('');
  const [notice,setNotice]=useState('');
  const mode=account.leaderboard_mode??(account.leaderboard_visible===false?'hidden':'nickname');
  async function change(value:LeaderboardMode){
    if(busy)return;
    setBusy(true);setError('');setNotice('');
    try {
      const saved=await accountCall<AccountAccess & {leaderboard_mode:LeaderboardMode}>('/leaderboard-mode','PATCH',{leaderboard_mode:value});
      onChanged({...account,...saved,leaderboard_visible:saved.leaderboard_mode!=='hidden'});
      setNotice('Налаштування рейтингу збережено.');
      refreshLeaderboard();
    }catch(e){setError((e as Error).message);}finally{setBusy(false);}
  }
  const help = {
    name: account.first_name && account.last_name ? 'У рейтингу відображатимуться ваше ім’я та прізвище.' :
      <>Вкажіть ім’я та прізвище в розділі <a href="#parameters/profile">«Особисті дані»</a>, щоб з’явитися в рейтингу.</>,
    nickname: account.nickname ? 'У рейтингу відображатиметься ваш псевдонім.' :
      <>Створіть псевдонім у розділі <a href="#parameters/profile">«Особисті дані»</a>, щоб з’явитися в рейтингу.</>,
    hidden: 'Ваш профіль приховано з рейтингу. Навчальна статистика зберігається.',
  };
  const review=mode==='hidden'?undefined:account.public_name_status;
  return <div className="settings-fields leaderboard-visibility">
    <SettingsSelect label="Відображення в рейтингу" aria-describedby={helpId} value={mode} disabled={busy}
      onChange={event=>void change(event.target.value as LeaderboardMode)}>
      {visibilityOptions.map(([value,label])=><option key={value} value={value}>{label}</option>)}
    </SettingsSelect>
    <p id={helpId} className="cabinet-muted">{mode==='nickname'&&account.nickname_change_required?
      <>Оновіть псевдонім у розділі <a href="#parameters/profile">«Особисті дані»</a>, щоб з’явитися в рейтингу.</>:
      review==='pending'?'Обране ім’я очікує перевірки. Результати навчання зберігаються.':
      review==='rejected'?<>Обране ім’я відхилено. Оновіть його в <a href="#parameters/profile">«Особистих даних»</a>.</>:help[mode]}</p>
    {error&&<p role="alert">{error}</p>}{notice&&<p role="status">{notice}</p>}
  </div>;
}
