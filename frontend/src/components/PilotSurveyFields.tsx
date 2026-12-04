import {useEffect,useId,useRef,useState} from 'react';
import {ChevronDown} from 'lucide-react';

export const pilotSurveyVersion='pilot-survey-v2';

const fields=[
  {key:'age',label:'Вікова група',options:[
    ['16-17','16–17'],['18-24','18–24'],['25-39','25–39'],['40-49','40–49'],['50+','50+'],
  ]},
  {key:'study',label:'Досвід вивчення ПДР',
    hint:'Оберіть найпросунутіший досягнутий етап. Якщо ви вже маєте посвідчення, отримане за попередньою процедурою, оберіть останній варіант.',
    options:[
      ['never','Раніше не вивчав(ла) ПДР'],
      ['self_study','Вивчаю ПДР самостійно'],
      ['driving_school','Навчаюся в автошколі'],
      ['theory_exam_passed','Склав(ла) теоретичний іспит, але ще не склав(ла) практичний'],
      ['theory_and_practical_passed','Склав(ла) теоретичний і практичний іспити'],
    ]},
  {key:'driving',label:'Досвід керування транспортним засобом',
    hint:'Керування з інструктором до отримання посвідчення також вважається практичним досвідом.',
    options:[
      ['never','Ніколи не керував(ла)'],
      ['practice_without_license','Маю досвід керування, але ще не отримав(ла) посвідчення водія'],
      ['under2','Менше 2 років водійського стажу'],
      ['2-5','Від 2 до 5 років водійського стажу'],
      ['6-10','Понад 5 до 10 років водійського стажу'],
      ['over10','Понад 10 років водійського стажу'],
    ]},
  {key:'familiarity',label:'Попереднє знайомство з реальними дорожніми ситуаціями',
    hint:'Як часто до дослідження ви спостерігали дорожні ситуації наживо, наприклад як пішохід чи пасажир? Врахуйте спостереження незалежно від водійського стажу та вивчення ПДР.',
    options:[
      ['rarely','Майже ніколи'],
      ['occasionally','Час від часу'],
      ['often','Регулярно'],
      ['daily','Майже щодня'],
    ]},
] as const;

const legacyFields=[
  fields[0],
  {key:'study',label:'Досвід вивчення ПДР',options:[
    ['never','Не вивчав(ла)'],['studied','Вивчав(ла), але ще не складав(ла) іспит'],
    ['failed','Складав(ла), але не склав(ла)'],['passed','Склав(ла) теоретичний іспит'],
  ]},
  {key:'driving',label:'Досвід керування',options:[
    ['never','Не керував(ла)'],['under2','Менше двох років'],['2-5','2–5 років'],['6-10','6–10 років'],['over10','Понад 10 років'],
  ]},
  {key:'familiarity',label:'Попереднє знайомство з дорожніми ситуаціями',options:[
    ['little','Майже не знайомий(а)'],['observed','Часто спостерігаю за водінням інших'],
    ['training','Знайомий(а) переважно через навчання'],['practice','Маю власний практичний досвід'],
  ]},
] as const;

export function surveySummary(questionnaire:Record<string,string>){
  const schema=questionnaire.version===pilotSurveyVersion?fields:legacyFields;
  return schema.map(({key,label,options})=>({key,label,answer:options.find(([value])=>value===questionnaire[key])?.[1]}));
}

export function surveyComplete(form:Record<string,string>){
  return fields.every(({key,options})=>options.some(([value])=>value===form[key]));
}

export function PilotSurveyFields({form,onChange}:{form:Record<string,string>;onChange:(form:Record<string,string>)=>void}){
  const title=useId();
  return <section className="pilot-survey-questions" aria-labelledby={title}>
    <h2 id={title}>Коротка анкета</h2>
    <p>Оберіть відповіді на всі чотири запитання</p>
    <ol className="pilot-survey-list" role="list">
      {fields.map((field,index)=><SurveyChoice key={field.key} field={field} number={index+1} value={form[field.key]}
        onChange={value=>onChange({...form,[field.key]:value})}/>)}
    </ol>
  </section>;
}

function SurveyChoice({field,number,value,onChange}:{field:(typeof fields)[number];number:number;value:string|undefined;onChange:(value:string)=>void}){
  const id=useId();
  const dialog=useRef<HTMLDialogElement>(null);
  const [open,setOpen]=useState(false);
  const hint='hint' in field?field.hint:undefined;
  useEffect(()=>{
    if(!open)return;
    const node=dialog.current;
    node?.showModal();
    return ()=>node?.close();
  },[open]);
  function close(){
    dialog.current?.close();
    setOpen(false);
  }

  return <li className="pilot-survey-item">
    <span className="pilot-survey-number" aria-hidden="true">{number}</span>
    <div className="pilot-survey-field">
    <span id={id+'-label'}>{field.label}</span>
    <span className="settings-select-control">
      <button type="button" className="pilot-survey-choice" aria-haspopup="dialog"
        aria-labelledby={id+'-label '+id+'-value'} aria-describedby={hint?id+'-hint':undefined} onClick={()=>setOpen(true)}>
        <span id={id+'-value'}>{field.options.find(([key])=>key===value)?.[1]??'Оберіть варіант'}</span>
      </button>
      <ChevronDown size={17} strokeWidth={1.75} aria-hidden="true"/>
    </span>
    {hint&&<small id={id+'-hint'}>{hint}</small>}
    {open&&<dialog ref={dialog} className="confirm-dialog settings-dialog pilot-survey-dialog" aria-labelledby={id+'-title'}
      onCancel={event=>{event.preventDefault();close();}}>
      <h2 id={id+'-title'}>{field.label}</h2>
      <div className="pilot-survey-options">{field.options.map(([key,title],index)=><button type="button" key={key}
        aria-pressed={value===key} autoFocus={value?value===key:index===0} onClick={()=>{onChange(key);close();}}>{title}</button>)}</div>
      <button type="button" className="button secondary" onClick={close}>Скасувати</button>
    </dialog>}
    </div>
  </li>;
}
