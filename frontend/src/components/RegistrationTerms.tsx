import { useId, useRef } from 'react';

export interface ServiceTerms {
  version:string;
  controller:string;
  contact:string;
  retention:string;
}

export function RegistrationTerms({terms,acceptance}:{
  terms:ServiceTerms;
  acceptance?:{checked:boolean;onChange:(checked:boolean)=>void};
}){
  const dialog=useRef<HTMLDialogElement>(null);
  const id=useId();
  const link=<a className="registration-terms-link" href={'#'+id+'-terms'} aria-haspopup="dialog"
    onClick={event=>{event.preventDefault();dialog.current?.showModal();}}>
    {acceptance?'умовами користування та обробки даних':'Умови користування та обробки даних'}
  </a>;
  return <>
    {acceptance?<div className="registration-terms-row">
      <input id={id+'-checkbox'} type="checkbox" checked={acceptance.checked} required
        aria-labelledby={id+'-label'} onChange={event=>acceptance.onChange(event.target.checked)}/>
      <span id={id+'-label'}><label htmlFor={id+'-checkbox'}>Погоджуюся з</label>{' '}{link}</span>
    </div>:link}
    <dialog id={id+'-terms'} ref={dialog} className="confirm-dialog settings-dialog quality-dialog service-terms-dialog"
      aria-labelledby={id+'-heading'}>
      <h2 id={id+'-heading'}>Умови користування та обробки даних</h2>
      <p>Версія {terms.version}</p>
      <p>Для входу, захисту акаунта та роботи навчальних функцій застосунок зберігає:</p>
      <ul>
        <li>Дані акаунта, підтверджені контакти й відомості про довірені пристрої.</li>
        <li>Відповіді, результати тестів та іспитів, прогрес, помилки й історію повторень.</li>
        <li>Закладки, налаштування та інші дані функцій, якими ви користуєтеся, зокрема звернення до підтримки.</li>
      </ul>
      <p>Ці дані потрібні, щоб відновлювати навчання, показувати результати, добирати повторення й виконувати запитані дії. Правова підстава необхідної обробки — укладення та виконання умов користування сервісом.</p>
      <p>Окреме добровільне рішення потрібне для додаткової поведінкової аналітики або участі в дослідженні. Прийняття цих умов не надає такої згоди.</p>
      <p>{terms.controller?'Володілець даних — '+terms.controller+'. ':'Відомості про володільця потрібно затвердити до публічного запуску. '}
        {terms.contact?'Контакт для запитів — '+terms.contact+'.':'Контакт для запитів також потрібно затвердити.'}</p>
      <p>{terms.retention?'Строки зберігання. '+terms.retention:'Строки зберігання для різних видів даних потрібно затвердити до публічного запуску.'}</p>
      <p>Ви можете запитати, які дані обробляються і кому вони передаються, отримати доступ до них, вимагати виправлення або видалення у випадках, передбачених законом, та звернутися до Уповноваженого Верховної Ради України з прав людини або до суду.</p>
      <div className="dialog-actions"><button type="button" className="button secondary" onClick={()=>dialog.current?.close()}>Закрити</button></div>
    </dialog>
  </>;
}
