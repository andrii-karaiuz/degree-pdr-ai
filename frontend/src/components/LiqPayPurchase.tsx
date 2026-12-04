import { useEffect, useRef, useState } from 'react';
import type { ReactNode } from 'react';
import { accountCall } from '../accountApi';

type Payment = {
  enabled:boolean;
  sandbox:boolean;
  active:boolean;
  state:'created'|'pending'|'paid'|'failed'|'reversed'|null;
};

export function LiqPayPurchase({onActivated, contact}: {onActivated?:()=>Promise<void>;contact:ReactNode}) {
  const [payment,setPayment] = useState<Payment>();
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState('');
  const [retry,setRetry] = useState(0);
  const activated = useRef(onActivated);
  activated.current = onActivated;
  useEffect(()=>{
    let mounted=true, fetching=false;
    let timer:ReturnType<typeof setTimeout>;
    async function refresh(){
      if(fetching)return;
      clearTimeout(timer);
      fetching=true;
      try {
        const next=await accountCall<Payment>('/payment');
        if(!mounted)return;
        setPayment(next);
        setError('');
        if(next.active)await activated.current?.();
        else if(next.state==='pending'||next.state==='created')timer=setTimeout(refresh,5000);
      } catch {
        if(mounted){setPayment(undefined);setError('Не вдалося перевірити стан онлайн-оплати.');}
      } finally {fetching=false;}
    }
    void refresh();
    window.addEventListener('pageshow',refresh);
    window.addEventListener('focus',refresh);
    return ()=>{mounted=false;clearTimeout(timer);window.removeEventListener('pageshow',refresh);window.removeEventListener('focus',refresh);};
  },[retry]);

  async function buy(){
    if(!payment?.enabled || busy)return;
    setBusy(true);
    setError('');
    try {
      const signed=await accountCall<{data:string;signature:string}>('/payment','POST');
      const form=document.createElement('form');
      form.method='POST';
      form.action='https://www.liqpay.ua/api/3/checkout';
      for(const name of ['data','signature'] as const){
        const input=document.createElement('input');
        input.type='hidden';input.name=name;input.value=signed[name];form.append(input);
      }
      document.body.append(form);
      form.submit();
      form.remove();
    } catch(e){setError((e as Error).message);}
    finally{setBusy(false);}
  }
  let message='Одноразова покупка. Доступ без обмеження строку.';
  if(payment?.state==='pending')message='Очікуємо підтвердження від LiqPay.';
  else if(payment?.state==='created')message='Замовлення очікує підтвердження. Якщо ви перервали оплату, її можна продовжити в LiqPay.';
  else if(payment?.state==='failed')message='Оплата не пройшла. Ви можете спробувати ще раз.';
  else if(payment?.state==='reversed')message='Платіж повернено.';
  else if(payment && !payment.enabled)message='Онлайн-оплата поки недоступна. Ви можете звернутися до автошколи.';
  return <>
    <div className="pro-purchase-actions">
      <button type="button" className="button primary liqpay-buy" disabled={!payment?.enabled||payment.active||payment.state==='pending'||busy} onClick={()=>void buy()}>Купити · 648 ₴</button>
      {contact}
    </div>
    <p className="pro-payment-note" aria-live="polite">{error||message} {payment?.sandbox && 'Тестовий режим LiqPay.'}
      {error && <button type="button" className="text-button" onClick={()=>setRetry(n=>n+1)}>Оновити</button>}
    </p>
  </>;
}
