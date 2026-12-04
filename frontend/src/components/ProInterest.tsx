import {createContext, useContext, useEffect, useId, useRef, useState} from 'react';
import type {ReactNode} from 'react';
import {LockKeyhole,X} from 'lucide-react';
import {accountCall} from '../accountApi';
import {SchoolContacts} from './SchoolPurchase';
import '../pro-interest.css';

export type ProFeature = 'explanations' | 'video' | 'ai_review';
export type ProSource = 'quiz' | 'exam_review' | 'practice_review' | 'theory_home' | 'video_link'
  | 'tests_home' | 'theory_section' | 'review_link';
type Placement = 'tests_home' | 'cabinet';
type Action = 'buy' | 'contact' | 'dismiss';
type Offer = {offer_id: string | null};
type Prompt = {id:string; feature:ProFeature; source:ProSource};
const purchaseLinks = import.meta.env.MODE !== 'google-play';

export const proFeatureLabels = {explanations:'Пояснення',video:'Відеолекції',ai_review:'Повторення'} satisfies Record<ProFeature,string>;
const reasons = {
  explanations:'Пояснення до запитань доступні з PRO.',
  video:'Навчальні відеолекції ПДР доступні з PRO.',
  ai_review:'Персональне повторення запитань і правил ПДР доступне з PRO.',
} satisfies Record<ProFeature,string>;

const ProAccess = createContext({locked:false, enabled:false, open:(_feature:ProFeature,_source:ProSource)=>{}});
export const useProAccess = () => useContext(ProAccess);

export function ProLock({size=18}:{size?:number}={}) {
  return <LockKeyhole className="pro-lock" size={size} strokeWidth={1.8} aria-hidden="true"/>;
}

function goToPro() {
  if(location.hash!=='#parameters')location.hash='#parameters';
  requestAnimationFrame(()=>{
    const heading=document.getElementById('account-heading');
    heading?.focus({preventScroll:true});
    heading?.scrollIntoView({block:'nearest'});
  });
}

export function ProInterest({enabled,advertise=true,children}:{enabled:boolean;advertise?:boolean;children:ReactNode}) {
  const [prompt,setPrompt]=useState<Prompt>();
  useEffect(()=>{if(!enabled)setPrompt(undefined);},[enabled]);
  function open(feature:ProFeature,source:ProSource) {
    if(enabled)setPrompt(current=>current??{id:crypto.randomUUID(),feature,source});
  }
  return <ProAccess.Provider value={{locked:enabled,enabled:enabled&&advertise,open}}>
    {children}
    {enabled&&prompt&&<ProDialog key={prompt.id} prompt={prompt} advertise={advertise} close={()=>setPrompt(undefined)}/>}
  </ProAccess.Provider>;
}

function ProDialog({prompt,close,advertise}:{prompt:Prompt;close:()=>void;advertise:boolean}) {
  const dialog=useRef<HTMLDialogElement>(null);
  const event=useRef<Promise<Offer|undefined>>(undefined);
  const queue=useRef<Promise<unknown>>(undefined);
  const ending=useRef(false);
  const [contacts,setContacts]=useState(false);
  const [offer,setOffer]=useState<string>();
  const id=useId();

  useEffect(()=>{
    if(!dialog.current?.open)dialog.current?.showModal();
    if(!dialog.current?.open||!advertise)return;
    let mounted=true;
    event.current??=accountCall<Offer>('/pro-interest/click','POST',{
      event_id:prompt.id,feature_key:prompt.feature,source_screen:prompt.source,personal_offer:purchaseLinks,
    }).catch(()=>undefined);
    void event.current.then(result=>{if(mounted&&result?.offer_id)setOffer(result.offer_id);});
    return ()=>{mounted=false;};
  },[prompt,advertise]);

  function track(action:Action) {
    if(!advertise)return;
    queue.current=(queue.current??event.current??Promise.resolve()).then(()=>
      accountCall(`/pro-interest/click/${prompt.id}/${action}`,'POST')).catch(()=>undefined);
  }

  function finish(action:'buy'|'dismiss') {
    if(ending.current)return;
    ending.current=true;
    track(action);
    dialog.current?.close();
    close();
    if(action==='buy')goToPro();
  }

  return <dialog ref={dialog} className="confirm-dialog settings-dialog pro-interest-dialog"
    aria-labelledby={`${id}-title`} aria-describedby={`${id}-reason`}
    onCancel={e=>{e.preventDefault();finish('dismiss');}} onClick={e=>{if(e.target===e.currentTarget)finish('dismiss');}}>
    <div className="pro-interest-content">
      <div className="pro-interest-heading"><ProLock size={21}/><h2 id={`${id}-title`}>Доступ PRO</h2>
        <button type="button" className="dialog-close pro-interest-close" aria-label="Закрити" onClick={()=>finish('dismiss')}><X size={18} aria-hidden="true"/></button>
      </div>
      <p id={`${id}-reason`}>{reasons[prompt.feature]}</p>
      <ul><li>Пояснення до запитань</li><li>Навчальні відеолекції</li><li>Персональне повторення</li></ul>
      {offer&&<OfferMessage id={offer}/>}
      {advertise&&purchaseLinks&&<><div className="pro-interest-actions">
        <button type="button" className="button primary" onClick={()=>finish('buy')}>Купити PRO</button>
        <button type="button" className="button secondary" id={`${id}-contact`} aria-expanded={contacts}
          aria-controls={`${id}-links`} onClick={()=>{if(!contacts)track('contact');setContacts(!contacts);}}>Зв’язатися з нами</button>
      </div>
      <SchoolContacts id={`${id}-links`} labelledBy={`${id}-contact`} visible={contacts}/></>}
    </div>
  </dialog>;
}

function OfferMessage({id,action=false,onHide}:{id:string;action?:boolean;onHide?:()=>void}) {
  useEffect(()=>{void accountCall(`/pro-interest/offer/${id}/shown`,'POST').catch(()=>{});},[id]);
  return <aside className="pro-interest-offer" aria-label="Персональна пропозиція">
    <strong>Пропозиція для вас</strong>
    <p>Пояснення, відеолекції та персональне повторення. Одноразова покупка — <span className="pro-interest-price">648 ₴</span>.</p>
    {action&&<div className="pro-interest-actions">
      <button type="button" className="button primary" onClick={()=>{onHide?.();goToPro();}}>Переглянути PRO</button>
      <button type="button" className="text-button" onClick={onHide}>Пізніше</button>
    </div>}
  </aside>;
}

export function ProOfferSpot({placement}:{placement:Placement}) {
  const {enabled}=useProAccess();
  const [offer,setOffer]=useState<string>();
  useEffect(()=>{
    if(!enabled||!purchaseLinks){setOffer(undefined);return;}
    let mounted=true;
    let request:Promise<Offer>|undefined;
    const check=()=>{
      if(request||document.visibilityState!=='visible')return;
      request=accountCall<Offer>('/pro-interest/offer','POST',{placement});
      void request.then(result=>{if(mounted&&result.offer_id)setOffer(result.offer_id);})
        .catch(()=>{}).finally(()=>{request=undefined;});
    };
    // A StrictMode setup that is immediately cleaned up must not reserve the offer.
    const initial=requestAnimationFrame(check);
    document.addEventListener('visibilitychange',check);
    window.addEventListener('pageshow',check);
    return ()=>{mounted=false;cancelAnimationFrame(initial);document.removeEventListener('visibilitychange',check);window.removeEventListener('pageshow',check);};
  },[enabled,placement]);
  return enabled&&offer?<OfferMessage id={offer} action onHide={()=>setOffer(undefined)}/>:null;
}
