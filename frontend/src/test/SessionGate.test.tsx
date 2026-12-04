import { act, fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { SessionGate } from '../components/SessionGate';

const guest={authenticated:false,school_access:false,admin:false,login:null,device_limit:3};
beforeEach(()=>{
  sessionStorage.setItem('pdr:splash:seen','1');
  history.replaceState({},'','/#parameters/profile');
});

it('holds a deep link until session resolution and fails closed when accounts are unavailable',async()=>{
  let resolve!:(response:Response)=>void;
  const fetcher=vi.fn(()=>new Promise<Response>(done=>{resolve=done;}));
  vi.stubGlobal('fetch',fetcher);
  render(<SessionGate/>);
  expect(screen.getByRole('status')).toHaveTextContent('Перевіряємо сеанс');
  expect(screen.queryByRole('textbox')).toBeNull();
  expect(screen.queryByRole('navigation')).toBeNull();
  await act(async()=>resolve(Response.json({csrf_token:'fixture'})));
  expect(await screen.findByRole('alert')).toHaveTextContent('Сервіс входу тимчасово недоступний');
  expect(fetcher).toHaveBeenCalledTimes(1);
  expect(location.hash).toBe('#parameters/profile');
});

it('sends a phone login through the existing SMS challenge without submitting a password',async()=>{
  const fetcher=vi.fn(async(path:string,init?:RequestInit)=>{
    if(path==='/api/session')return Response.json({csrf_token:'fixture',account:guest});
    if(path==='/api/account')return Response.json(guest);
    if(path==='/api/account/methods')return Response.json({email:true,phone:true,google:false});
    if(path==='/api/account/challenge'){
      expect(JSON.parse(String(init?.body))).toEqual({purpose:'login',channel:'phone',destination:'+380501234567'});
      return Response.json({id:'challenge'});
    }
    throw Error('Unexpected request '+path);
  });
  vi.stubGlobal('fetch',fetcher);
  render(<SessionGate/>);
  expect(await screen.findByAltText('Білий навчальний автомобіль')).toBeVisible();
  expect(screen.queryByLabelText('Email, номер телефону або логін')).toBeNull();
  fireEvent.click(screen.getByRole('button',{name:/^Увійти$/}));
  fireEvent.change(await screen.findByLabelText('Email, номер телефону або логін'),{target:{value:'+380501234567'}});
  expect(screen.getByLabelText('Пароль',{exact:true})).toBeVisible();
  fireEvent.click(screen.getByRole('button',{name:'Увійти через SMS'}));
  fireEvent.click(screen.getByRole('button',{name:'Надіслати код'}));
  expect(await screen.findByLabelText('Код підтвердження')).toBeVisible();
  expect(screen.queryByRole('navigation')).toBeNull();
});

it.each([true,false])('uses a normalized phone and the account password when SMS availability is %s',async phone=>{
  const fetcher=vi.fn(async(path:string,init?:RequestInit)=>{
    if(path==='/api/session')return Response.json({csrf_token:'fixture',account:guest});
    if(path==='/api/account')return Response.json(guest);
    if(path==='/api/account/methods')return Response.json({email:true,phone,google:false});
    if(path==='/api/account/login'){
      expect(JSON.parse(String(init?.body))).toEqual({login:'+380681953488',password:'Existing account password 1'});
      return Response.json({detail:'Неправильний логін або пароль'},{status:401});
    }
    throw Error('Unexpected request '+path);
  });
  vi.stubGlobal('fetch',fetcher);
  history.replaceState({},'','/?auth=password#parameters/profile');
  render(<SessionGate/>);
  fireEvent.change(await screen.findByLabelText('Email, номер телефону або логін'),{target:{value:'(068) 195-34-88'}});
  fireEvent.change(screen.getByLabelText('Пароль',{exact:true}),{target:{value:'Existing account password 1'}});
  fireEvent.click(screen.getByRole('button',{name:/^Увійти$/}));
  expect(await screen.findByRole('alert')).toHaveTextContent('Неправильний логін або пароль');
  expect(fetcher.mock.calls.some(([path])=>path==='/api/account/login')).toBe(true);
  expect(fetcher.mock.calls.some(([path])=>path==='/api/account/challenge')).toBe(false);
});

it('shows only the server message beneath the password form when the login is blocked',async()=>{
  let attempts=0;
  vi.stubGlobal('fetch',vi.fn(async(path:string)=>{
    if(path==='/api/session')return Response.json({csrf_token:'fixture',account:guest});
    if(path==='/api/account')return Response.json(guest);
    if(path==='/api/account/methods')return Response.json({email:true,phone:false,google:false});
    if(path==='/api/account/login')return ++attempts<5
      ?Response.json({detail:'Неправильний логін або пароль'},{status:401})
      :Response.json({detail:'Забагато спроб входу. Спробуйте ще раз через 20 хвилин'},{status:429});
    throw Error('Unexpected request '+path);
  }));
  history.replaceState({},'','/?auth=password');
  const {container}=render(<SessionGate/>);
  fireEvent.change(await screen.findByLabelText('Email, номер телефону або логін'),{target:{value:'learner@example.test'}});
  fireEvent.change(screen.getByLabelText('Пароль',{exact:true}),{target:{value:'Wrong password 9'}});
  const submit=screen.getByRole('button',{name:/^Увійти$/});
  for(let index=0;index<5;index++){
    await act(async()=>fireEvent.click(submit));
    const feedback=screen.getByRole('alert');
    expect(feedback).toHaveTextContent(index<4?'Неправильний логін або пароль':'Забагато спроб входу. Спробуйте ще раз через 20 хвилин');
    expect(feedback.tagName).toBe('P');
    expect(feedback.previousElementSibling).toBe(submit);
    expect(feedback).not.toHaveClass('auth-error');
  }
  expect(screen.queryByRole('progressbar')).toBeNull();
  expect(container.querySelector('meter, [role="timer"]')).toBeNull();
});
