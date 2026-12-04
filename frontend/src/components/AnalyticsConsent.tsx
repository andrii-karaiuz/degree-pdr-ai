import { useEffect, useState } from 'react';
import { accountCall } from '../accountApi';
import { Notice } from './Shared';
import { announceConsentChange } from '../learningInteractionBuffer';

interface ConsentState {
  consent:{granted:boolean}|null;
  has_data:boolean;
  active?:boolean;
  policy?:{version:string;controller:string;email:string;retention_days:number;scope?:string}|null;
  research_policy?:{version:string;description:string}|null;
  research_active?:boolean;
  research_granted?:boolean;
}

export function LegacyAnalyticsControls(){
  const [state,setState]=useState<ConsentState>();
  const [error,setError]=useState('');
  const [busy,setBusy]=useState(false);
  const [retry,setRetry]=useState(0);
  const [feedback,setFeedback]=useState('');
  const [accepted,setAccepted]=useState(false);
  const [researchAccepted,setResearchAccepted]=useState(false);
  useEffect(()=>{
    let active=true;
    setError('');
    void accountCall<ConsentState>('/analytics-consent').then(result=>{if(active)setState(result);})
      .catch(e=>{if(active)setError(e.message);});
    return()=>{active=false;};
  },[retry]);
  async function update(remove:boolean,grant=false,research=false){
    if(remove&&!window.confirm('Видалити додаткові дані та відкликати згоду? Звичайна історія навчання збережеться.'))return;
    setBusy(true);setError('');setFeedback('');
    try{
      if(remove){
        await accountCall('/analytics/answer-time','DELETE');
        const current=await accountCall<ConsentState>('/analytics-consent');
        setState(current);announceConsentChange(true);
      }else{
        const version=research?state?.research_policy?.version:state?.policy?.version;
        setState(await accountCall<ConsentState>(research?'/analytics-research-consent':'/analytics-consent','PUT',{
          granted:grant,...(grant?{policy_version:version}:{})}));
        if(!research)announceConsentChange(!grant);
      }
      setAccepted(false);setResearchAccepted(false);
      setFeedback(remove?'Додаткові дані видалено.':grant?'Добровільну згоду збережено.':'Згоду відкликано.');
    }catch(e){setError((e as Error).message);}
    finally{setBusy(false);}
  }
  const currentPolicy=state?.policy?.scope==='learning_interactions_v1'?state.policy:null;
  return <>
    {error&&<Notice retry={()=>setRetry(value=>value+1)}>{error}</Notice>}
    {(currentPolicy||state?.consent?.granted||state?.has_data||state?.research_granted)&&<details className="legacy-analytics-controls analytics-consent-panel">
      <summary>{currentPolicy?'Додаткова навчальна аналітика':'Керування додатковими даними'}</summary>
      <p>Ці дії стосуються лише додаткової аналітики. Звичайна історія навчання збережеться.</p>
      {currentPolicy&&<>
        <p>За вашою згодою застосунок зберігає активний час і час на екрані запитання, переходи, пропуски, повернення, відкриття пояснень і теорії, збільшення ілюстрацій та підсумки наведень на варіанти відповіді. Дані допомагають оцінювати та вдосконалювати добір навчальних вправ.</p>
        <p>На комп’ютері передаються лише кількість наведень, переходів і повернень між варіантами та їхня сумарна тривалість. Облік не включає координати, натискання клавіш чи вміст полів.</p>
        <p>Якщо поведінкова адаптація ввімкнена, повторні спостереження разом із підтвердженими помилками можуть вплинути на порядок матеріалу й кількість пояснень у повторенні. Повільна правильна відповідь сама по собі не впливає на оцінку засвоєння.</p>
        <p>Володілець даних — {currentPolicy.controller}. Строк зберігання — {currentPolicy.retention_days} дн. Версія умов — {currentPolicy.version}. Запити про дані можна надіслати на <a href={`mailto:${currentPolicy.email}`}>{currentPolicy.email}</a>.</p>
        {state?.active?<p><strong>Додаткову аналітику дозволено.</strong></p>:<>
          <label><input type="checkbox" checked={accepted} onChange={event=>setAccepted(event.target.checked)}/> Добровільно погоджуюся на додатковий облік</label>
          <button type="button" className="button secondary" disabled={busy||!accepted} onClick={()=>void update(false,true)}>Надати згоду</button>
        </>}
      </>}
      <div className="account-actions">
        {state?.consent?.granted&&<button className="button secondary" type="button" disabled={busy}
          onClick={()=>void update(false)}>Відкликати згоду</button>}
        {state?.has_data&&<button className="text-button" type="button" disabled={busy}
          onClick={()=>void update(true)}>Видалити додаткові дані</button>}
      </div>
      {state?.active&&state.research_policy&&<>
        <h3>Участь у дослідженні</h3>
        <p>{state.research_policy.description}</p>
        <p>Версія умов дослідження — {state.research_policy.version}.</p>
        {!state.research_active&&<>
          <label><input type="checkbox" checked={researchAccepted} onChange={event=>setResearchAccepted(event.target.checked)}/> Погоджуюся на використання псевдонімізованої навчальної вибірки для цього дослідження</label>
          <button type="button" className="button secondary" disabled={busy||!researchAccepted} onClick={()=>void update(false,true,true)}>Погодитися на участь</button>
        </>}
      </>}
      {state?.research_granted&&<button type="button" className="text-button" disabled={busy} onClick={()=>void update(false,false,true)}>Відкликати згоду на дослідження</button>}
    </details>}
    {feedback&&<p role="status">{feedback}</p>}
  </>;
}
