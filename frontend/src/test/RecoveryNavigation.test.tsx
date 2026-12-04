import { fireEvent, render, screen, within } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { AccountSettings } from '../components/AccountSettings';

const guest={authenticated:false,school_access:false,admin:false,login:null,device_limit:3};
let emailEnabled=true;
beforeEach(()=>{
  emailEnabled=true;
  history.replaceState({},'','/?auth=recover');
  vi.stubGlobal('fetch',vi.fn(async(path:string)=>{
    if(path==='/api/session')return Response.json({csrf_token:'fixture',account:guest});
    if(path==='/api/account')return Response.json(guest);
    if(path==='/api/account/methods')return Response.json({email:emailEnabled,phone:false,google:false});
    if(path==='/api/account/challenge')return Response.json({id:'recovery-fixture'});
    throw Error('Unexpected request '+path);
  }));
});

it('places the key route below send code and the login route last, without submitting when navigating',async()=>{
  render(<AccountSettings page="auth"/>);
  const send=await screen.findByRole('button',{name:'Надіслати код'});
  const form=send.closest('form')!;
  const buttons=within(form).getAllByRole('button');
  expect(buttons.map(button=>button.textContent?.trim())).toEqual([
    'Надіслати код','Маю резервний ключ','Повернутися до входу',
  ]);
  expect(screen.queryByRole('button',{name:'На початковий екран'})).toBeNull();
  fireEvent.click(buttons[1]);
  expect(await screen.findByRole('heading',{name:'Відновлення за резервним ключем'})).toBeVisible();
  expect(screen.getByLabelText('Ключ відновлення')).toHaveAttribute('type','password');
  fireEvent.click(screen.getByRole('button',{name:'Повернутися до входу'}));
  expect(await screen.findByRole('heading',{name:'Вхід до акаунта'})).toBeVisible();
  expect(location.search).toBe('?auth=password');
  expect(vi.mocked(fetch).mock.calls.every(([,init])=>!init?.method||init.method==='GET')).toBe(true);
});

it('preserves the recovery challenge request and keeps login last on the code screen',async()=>{
  render(<AccountSettings page="auth"/>);
  const send=await screen.findByRole('button',{name:'Надіслати код'});
  fireEvent.change(screen.getByLabelText('Email'),{target:{value:'learner@example.test'}});
  fireEvent.click(send);
  const code=await screen.findByLabelText('Код підтвердження');
  const form=code.closest('form')!;
  expect(screen.getByLabelText('Новий пароль')).toHaveAttribute('type','password');
  expect(screen.queryByRole('button',{name:'На початковий екран'})).toBeNull();
  const request=vi.mocked(fetch).mock.calls.find(([path])=>path==='/api/account/challenge')!;
  expect(request[1]?.method).toBe('POST');
  expect(JSON.parse(String(request[1]?.body))).toEqual({channel:'email',purpose:'recover',destination:'learner@example.test'});
  const back=within(form).getByRole('button',{name:'Повернутися до входу'});
  expect(within(form).getAllByRole('button').at(-1)).toBe(back);
  fireEvent.click(back);
  expect(await screen.findByRole('heading',{name:'Вхід до акаунта'})).toBeVisible();
});

it('keeps key recovery and login available when delivery services are disabled',async()=>{
  emailEnabled=false;
  render(<AccountSettings page="auth"/>);
  fireEvent.click(await screen.findByRole('button',{name:'Маю резервний ключ'}));
  expect(await screen.findByLabelText('Ключ відновлення')).toBeVisible();
  fireEvent.click(screen.getByRole('button',{name:'Повернутися до входу'}));
  expect(await screen.findByRole('heading',{name:'Вхід до акаунта'})).toBeVisible();
});
