import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { AccountAccess } from '../api';
import { AccountSettings } from '../components/AccountSettings';
import { SchoolPurchase } from '../components/SchoolPurchase';
import { LiqPayPurchase } from '../components/LiqPayPurchase';

const buttonName = "Зв'язатися з нами";
const learner: AccountAccess = {
  authenticated: true, login: 'learner@example.test', admin: false, school_access: false, device_limit: 3,
};

function renderAccount(initial: AccountAccess, mode = 'production') {
  vi.stubEnv('MODE', mode);
  let account = initial;
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    if (url === '/api/session') return Response.json({ csrf_token: 'synthetic', account });
    if (url === '/api/account') return Response.json(account);
    if (url === '/api/account/payment') return Response.json({enabled:false, active:false, state:null, sandbox:false});
    if (url === '/api/account/methods') return Response.json({ email: true, phone: false, google: false });
    if (url === '/api/account/activate') {
      expect(JSON.parse(String(init?.body))).toEqual({ code: '01234567' });
      account = { ...account, school_access: true };
      return Response.json(account);
    }
    throw new Error('Unexpected request ' + url);
  }));
  render(<AccountSettings />);
}

afterEach(() => { vi.unstubAllEnvs(); vi.unstubAllGlobals(); });

describe('School purchase contacts', () => {
  it('posts the backend-signed fields to official Checkout and waits for server activation', async () => {
    let state = {enabled:true,active:false,state:'created',sandbox:true};
    const fetcher = vi.fn(async (url:string,init?:RequestInit)=>{
      if(url==='/api/session')return Response.json({csrf_token:'fixture',account:learner});
      expect(url).toBe('/api/account/payment');
      return Response.json(init?.method==='POST'?{data:'signed-data',signature:'test-signature'}:state);
    });
    vi.stubGlobal('fetch',fetcher);
    const submit=vi.spyOn(HTMLFormElement.prototype,'submit').mockImplementation(function(this:HTMLFormElement){
      expect(this.method).toBe('post');
      expect(this.action).toBe('https://www.liqpay.ua/api/3/checkout');
      expect(Object.fromEntries(new FormData(this))).toEqual({data:'signed-data',signature:'test-signature'});
    });
    const active=vi.fn(async()=>{});
    render(<LiqPayPurchase contact={null} onActivated={active}/>);
    const buy=screen.getByRole('button',{name:'Купити · 648 ₴'});
    await waitFor(()=>expect(buy).toBeEnabled());
    fireEvent.click(buy);
    await waitFor(()=>expect(submit).toHaveBeenCalledOnce());
    state={...state,state:'pending'};
    fireEvent(window,new Event('pageshow'));
    expect(await screen.findByText(/Очікуємо підтвердження від LiqPay/)).toBeVisible();
    expect(buy).toBeDisabled();
    expect(active).not.toHaveBeenCalled();
    state={...state,state:'paid',active:true};
    fireEvent(window,new Event('focus'));
    await waitFor(()=>expect(active).toHaveBeenCalledOnce());
  });
  it('clears the copy confirmation after a short delay', async () => {
    vi.useFakeTimers();
    try {
      vi.stubGlobal('navigator',{userAgent:'Desktop Chrome',clipboard:{writeText:vi.fn().mockResolvedValue(undefined)}});
      render(<SchoolPurchase/>);
      fireEvent.click(screen.getByRole('button',{name:buttonName}));
      await act(async()=>fireEvent.click(screen.getByRole('button',{name:'Скопіювати номер телефону'})));
      expect(screen.getByRole('status')).toHaveTextContent('Номер скопійовано');
      act(()=>vi.advanceTimersByTime(2600));
      expect(screen.queryByRole('status')).toBeNull();
    } finally { vi.useRealTimers(); }
  });
  it('shows the phone field, four compact actions and hides them after activation', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    vi.stubGlobal('navigator', { userAgent: 'Desktop Chrome', clipboard: { writeText } });
    renderAccount(learner);
    const button = await screen.findByRole('button', { name: buttonName });
    expect(screen.getByRole('button',{name:'Купити · 648 ₴'})).toBeDisabled();
    const info=screen.getByRole('button',{name:'Переваги PRO'});
    fireEvent.click(info);
    expect(screen.getByText('Персональне повторення')).toBeVisible();
    fireEvent.click(info);
    expect(info).toHaveAttribute('aria-expanded','false');
    expect(button).toHaveAttribute('aria-expanded', 'false');
    expect(screen.queryByRole('link', { name: 'Viber' })).toBeNull();
    fireEvent.click(button);
    const contacts = within(screen.getByRole('region', { name: buttonName }));
    expect(contacts.getAllByRole('listitem')).toHaveLength(4);
    expect(contacts.getByText('+380 68 77 800 77')).toBeVisible();
    expect(contacts.getByRole('link', { name: 'Телефон' })).toHaveAttribute('href','tel:+380687780077');
    fireEvent.click(contacts.getByRole('button', { name: 'Скопіювати номер телефону' }));
    expect(writeText).toHaveBeenCalledWith('+380687780077');
    expect(await contacts.findByRole('status')).toHaveTextContent('Номер скопійовано');
    expect(contacts.getByRole('link', { name: 'Viber' })).toHaveAttribute('href', 'viber://chat?number=%2B380687780077');
    expect(contacts.getByRole('link', { name: 'Telegram' })).toHaveAttribute('href', 'https://t.me/driveschools');
    expect(contacts.getByRole('link', { name: 'WhatsApp' })).toHaveAttribute('href', 'https://wa.me/380687780077');
    for(const name of ['Viber','Telegram','WhatsApp']) {
      const logo=contacts.getByRole('link',{name}).querySelector('img');
      expect(logo).toHaveAttribute('alt','');
      expect(logo).toHaveAttribute('width','18');
      expect(logo?.getAttribute('src')).toMatch(/\.svg|^data:image\/svg\+xml/);
    }
    expect(contacts.getByRole('link',{name:'Телефон'}).querySelector('svg')).not.toBeNull();
    expect(contacts.queryByText('У застосунку')).toBeNull();
    fireEvent.click(button);
    expect(screen.queryByRole('region', { name: buttonName })).toBeNull();
    fireEvent.change(screen.getByLabelText('8-значний код'), { target: { value: '01234567' } });
    fireEvent.click(screen.getByRole('button', { name: 'Активувати' }));
    await waitFor(() => expect(screen.queryByRole('button', { name: buttonName })).toBeNull());
    expect(await screen.findByText('PRO активний', { exact: true })).toBeVisible();
  });

  it('uses the dialer on Android and offers truthful Viber fallback when copying fails', async () => {
    const writeText = vi.fn().mockRejectedValue(new Error('Clipboard denied'));
    vi.stubGlobal('navigator', { userAgent: 'Mozilla/5.0 (Linux; Android 15) Mobile', clipboard: { writeText } });
    renderAccount(learner);
    fireEvent.click(await screen.findByRole('button', { name: buttonName }));
    const contacts = within(screen.getByRole('region', { name: buttonName }));
    expect(contacts.getByRole('link', { name: 'Телефон' })).toHaveAttribute('href', 'tel:+380687780077');
    const viber = contacts.getByRole('link', { name: 'Viber' });
    viber.addEventListener('click', event => event.preventDefault());
    fireEvent.click(viber);
    expect(contacts.queryByRole('status')).toBeNull();
    fireEvent.click(contacts.getByRole('button', { name: 'скопіюйте номер' }));
    expect(writeText).toHaveBeenCalledWith('+380687780077');
    expect(await contacts.findByRole('status')).toHaveTextContent('Не вдалося скопіювати');
    expect(contacts.queryByText('Номер скопійовано', { exact: true })).toBeNull();
  });

  it.each([{ admin: true }, { school_access: true }])('hides purchase contacts for %j', async (overrides) => {
    renderAccount({ ...learner, ...overrides });
    await screen.findByRole('button', { name: 'Вийти' });
    expect(screen.queryByRole('button', { name: buttonName })).toBeNull();
  });

  it('keeps activation available in the Google Play build', async () => {
    renderAccount(learner, 'google-play');
    expect(await screen.findByLabelText('8-значний код')).toBeVisible();
    expect(screen.queryByRole('button', { name: buttonName })).toBeNull();
  });
});
