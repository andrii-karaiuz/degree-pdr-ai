import { useEffect, useId, useRef, useState } from 'react';
import { ChevronDown, Copy, Phone } from 'lucide-react';
import viberIcon from '../assets/contacts/viber.svg';
import telegramIcon from '../assets/contacts/telegram.svg';
import whatsappIcon from '../assets/contacts/whatsapp.svg';
import { LiqPayPurchase } from './LiqPayPurchase';

const phone = '+380687780077';
const telegram = 'driveschools';
const buttonLabel = "Зв'язатися з нами";

function isMobileDevice() {
  const browser = navigator as Navigator & { userAgentData?: { mobile: boolean } };
  return browser.userAgentData?.mobile === true ||
    /Android|iPhone|iPad|iPod|Mobile/i.test(navigator.userAgent) ||
    (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
}

export function SchoolPurchase({onActivated}: {onActivated?:()=>Promise<void>} = {}) {
  const id = useId();
  const [open, setOpen] = useState(false);
  const contactButton = <button className="button secondary school-purchase-button" type="button" id={id + '-button'}
      aria-expanded={open} aria-controls={id} onClick={() => setOpen(!open)}>
      {buttonLabel} <ChevronDown size={16} aria-hidden="true" />
    </button>;
  return <div className="school-purchase">
    <LiqPayPurchase onActivated={onActivated} contact={contactButton}/>
    <SchoolContacts id={id} labelledBy={id + '-button'} visible={open}
      description="Зв’яжіться з автошколою, щоб придбати доступ до відеолекцій і пояснень та отримати 8-значний код активації."/>
  </div>;
}

export function SchoolContacts({id,labelledBy,visible=true,description}: {
  id?:string;labelledBy:string;visible?:boolean;description?:string;
}) {
  const [showViberHelp, setShowViberHelp] = useState(false);
  const [copyStatus, setCopyStatus] = useState('');
  const copyTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const mobile = isMobileDevice();
  useEffect(() => () => clearTimeout(copyTimer.current), []);
  useEffect(() => {
    if (!visible) { clearTimeout(copyTimer.current); setCopyStatus(''); }
  }, [visible]);

  async function copyPhone() {
    clearTimeout(copyTimer.current);
    setCopyStatus('');
    try {
      await navigator.clipboard.writeText(phone);
      setCopyStatus('Номер скопійовано');
      copyTimer.current = setTimeout(() => setCopyStatus(''), 2500);
    } catch {
      setCopyStatus('Не вдалося скопіювати номер. Спробуйте інший спосіб зв’язку.');
    }
  }

  return <section className="school-purchase-panel" id={id} aria-labelledby={labelledBy} hidden={!visible}>
      {description&&<p>{description}</p>}
      <div className="school-purchase-phone">
        {mobile ? <a href={`tel:${phone}`}>+380 68 77 800 77</a> : <span>+380 68 77 800 77</span>}
        <button type="button" aria-label="Скопіювати номер телефону" title="Скопіювати номер"
          onClick={() => void copyPhone()}><Copy size={18} aria-hidden="true" /></button>
      </div>
      <ul className="school-purchase-links">
        <li><a href={`tel:${phone}`}><Phone size={18} aria-hidden="true"/>Телефон</a></li>
        <li><a href={`viber://chat?number=${encodeURIComponent(phone)}`} onClick={() => setShowViberHelp(true)}><img src={viberIcon} alt="" width="18" height="18"/>Viber</a></li>
        <li><a href={`https://t.me/${telegram}`} target="_blank" rel="noopener noreferrer"><img src={telegramIcon} alt="" width="18" height="18"/>Telegram</a></li>
        <li><a href={`https://wa.me/${phone.slice(1)}`} target="_blank" rel="noopener noreferrer"><img src={whatsappIcon} alt="" width="18" height="18"/>WhatsApp</a></li>
      </ul>
      {showViberHelp && <p className="school-purchase-viber-help">Якщо Viber не відкрився,{' '}
        <button type="button" className="text-button" onClick={() => void copyPhone()}>скопіюйте номер</button>.
      </p>}
      {copyStatus && <p role="status">{copyStatus}</p>}
    </section>;
}
