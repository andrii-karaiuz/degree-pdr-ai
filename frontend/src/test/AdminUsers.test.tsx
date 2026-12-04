import { useState } from 'react';
import { fireEvent,render,screen,waitFor,within } from '@testing-library/react';
import { beforeEach,expect,it,vi } from 'vitest';
import type { AccountAccess } from '../api';
import { accountCall } from '../accountApi';
import { AdminUsers } from '../components/AdminUsers';
import { UserLeaderboard } from '../components/UserLeaderboard';

vi.mock('../accountApi',()=>({accountCall:vi.fn()}));
vi.mock('../components/AdminConfirmation',()=>({AdminConfirmation:({onConfirmed}:{onConfirmed:(value:AccountAccess)=>void})=>
  <button onClick={()=>onConfirmed({authenticated:true,admin:true,recent_confirmation:true} as AccountAccess)}>Підтвердити особу</button>}));
const call=vi.mocked(accountCall);
const initial={id:'user-id',user_number:10001,full_name:'Бляхар Олена Петрівна',nickname:'Водійка',email:'private@example.test',phone:'+380681953488',
  email_verified:true,phone_verified:false,position:4,points:119,unique_questions:100,perfect_topics:2,passed_exams:3,
  access:'pro',created_at:'2026-01-01T12:00:00Z',last_login_at:'2026-02-01T12:00:00Z',school_until:null,
  leaderboard_mode:'nickname',status:'active',blocked_until:null,ranking_hidden_until:null,is_test:false,device_count:2,student_number:21,
  public_names:[{source:'nickname',value:'Водійка',status:'pending',reason:'Потрібна перевірка',requires_change:false,updated_at:'2026-01-01T12:00:00Z'}],
  pro_codes:[{id:'code-id',student_number:21,redeemed_at:'2026-01-01T12:00:00Z',revoked_at:null}],
  device_denials:[],rating_events:[]};
let user:typeof initial;
beforeEach(()=>{
  user=structuredClone(initial);call.mockReset();
  call.mockImplementation(async(path,method,body)=>{
    if(path.startsWith('/admin/users?'))return {items:[user],total:1,pages:1,offset:0,has_more:false};
    if(path==='/admin/users/user-id')return user;
    if(path==='/admin/users/user-id/moderation'&&method==='POST'){
      expect(body).toMatchObject({action:'require_change',source:'nickname',value:'Водійка',reason:'Потрібна зміна'});
      user={...user,position:null as unknown as number,public_names:[{...user.public_names[0],status:'rejected',requires_change:true}]};
      return user;
    }
    throw Error('Unexpected admin users call '+path);
  });
});
function Harness({recent=true,moderation=false,onAccess=vi.fn(),onDevices=vi.fn()}:{
  recent?:boolean;moderation?:boolean;onAccess?:(number:number)=>void;onDevices?:(id:string)=>void}){
  const [account,setAccount]=useState({authenticated:true,admin:true,recent_confirmation:recent} as AccountAccess);
  return <AdminUsers account={account} onAccount={setAccount} moderation={moderation} onAccess={onAccess} onDevices={onDevices}/>;
}

it('preserves search and filters when opening a real account card and returning',async()=>{
  call.mockImplementation(async path=>path.startsWith('/admin/users?')
    ?{items:[user],total:32,pages:2,offset:Number(new URLSearchParams(path.split('?')[1]).get('offset')),has_more:!path.includes('offset=25')}:user);
  render(<Harness/>);
  await screen.findByRole('row',{name:/Користувач № 10001/});
  fireEvent.change(screen.getByLabelText('Пошук користувачів'),{target:{value:'private@example.test'}});
  fireEvent.change(screen.getByLabelText('Доступ'),{target:{value:'pro'}});
  fireEvent.change(screen.getByLabelText('Участь у рейтингу'),{target:{value:'public'}});
  fireEvent.change(screen.getByLabelText('Сортування'),{target:{value:'points'}});
  fireEvent.change(screen.getByLabelText('Порядок'),{target:{value:'asc'}});
  fireEvent.change(screen.getByLabelText('Статус акаунта'),{target:{value:'active'}});
  fireEvent.change(screen.getByLabelText('Зареєстровані від'),{target:{value:'2025-01-01'}});
  fireEvent.change(screen.getByLabelText('Записів на сторінці'),{target:{value:'25'}});
  await waitFor(()=>expect(call.mock.calls.some(([path])=>path.includes('q=private%40example.test')&&path.includes('page_size=25'))).toBe(true));
  await waitFor(()=>expect(screen.getByRole('button',{name:'Далі'})).toBeEnabled());
  fireEvent.click(screen.getByRole('button',{name:'Далі'}));
  await screen.findByText('Сторінка 2 із 2');
  fireEvent.click(screen.getByRole('row',{name:/Користувач № 10001/}));
  const card=within(await screen.findByRole('region',{name:'Картка користувача'}));
  expect(card.getByText('100 × 1 = 100')).toBeVisible();
  expect(card.getByText('2 × 5 = 10')).toBeVisible();
  expect(card.getByText('3 × 3 = 9')).toBeVisible();
  expect(card.getByText('119 балів')).toBeVisible();
  fireEvent.click(screen.getByRole('button',{name:'← До списку користувачів'}));
  expect(screen.getByLabelText('Пошук користувачів')).toHaveValue('private@example.test');
  expect(screen.getByLabelText('Доступ')).toHaveValue('pro');
  expect(screen.getByLabelText('Участь у рейтингу')).toHaveValue('public');
  expect(screen.getByLabelText('Сортування')).toHaveValue('points');
  expect(screen.getByLabelText('Порядок')).toHaveValue('asc');
  expect(screen.getByLabelText('Статус акаунта')).toHaveValue('active');
  expect(screen.getByLabelText('Зареєстровані від')).toHaveValue('2025-01-01');
  expect(screen.getByLabelText('Записів на сторінці')).toHaveValue('25');
  expect(screen.getByText('Сторінка 2 із 2')).toBeVisible();
});

it('requires identity and a reason for moderation, then retains points and PRO',async()=>{
  render(<Harness recent={false} moderation/>);
  fireEvent.click(await screen.findByRole('button',{name:'Бляхар Олена Петрівна'}));
  fireEvent.click(await screen.findByRole('button',{name:'Вимагати зміну псевдоніма'}));
  fireEvent.change(screen.getByLabelText('Причина рішення'),{target:{value:'Потрібна зміна'}});
  expect(screen.getByRole('button',{name:'Підтвердити рішення'})).toBeDisabled();
  expect(call.mock.calls.some(([,method])=>method==='POST')).toBe(false);
  fireEvent.click(screen.getByRole('button',{name:'Підтвердити особу'}));
  fireEvent.click(screen.getByRole('button',{name:'Підтвердити рішення'}));
  expect(await screen.findByRole('status')).toHaveTextContent('Рішення збережено в журналі.');
  expect(screen.queryByRole('region',{name:'Картка користувача'})).toBeNull();
  expect(screen.getByText(/Потрібна зміна псевдоніма/)).toBeVisible();
  expect(user.access).toBe('pro');expect(user.points).toBe(119);
});

it('opens existing device and PRO controls through callbacks without duplicate forms',async()=>{
  const devices=vi.fn(),access=vi.fn();render(<Harness onDevices={devices} onAccess={access}/>);
  fireEvent.click(await screen.findByRole('row',{name:/Користувач № 10001/}));
  fireEvent.click(await screen.findByRole('button',{name:'Пристрої та сеанси'}));
  expect(devices).toHaveBeenCalledWith('user-id');
  fireEvent.click(screen.getByRole('button',{name:'Запис доступу PRO'}));
  expect(access).toHaveBeenCalledWith(21);
  expect(screen.queryByLabelText('Поточний пароль')).toBeNull();
});

it('links the displayed code to its access record and groups the user facts',async()=>{
  const onAccess=vi.fn();
  user={...user,public_names:[{...user.public_names[0],value:'',status:'approved',reason:''}]};
  const detail={...user,pro_activation:{code:'01923456',student_number:21,method:'self'}};
  call.mockImplementation(async path=>path.includes('?')
    ?{items:[detail],total:1,pages:1,offset:0,has_more:false}:detail);
  render(<Harness onAccess={onAccess}/>);
  expect(await screen.findByText('10001')).toBeVisible();
  expect(screen.getByRole('columnheader',{name:'Код'})).toBeVisible();
  fireEvent.click(screen.getByRole('button',{name:'Відкрити запис для коду 01923456'}));
  expect(onAccess).toHaveBeenCalledWith(21);
  expect(screen.queryByRole('region',{name:'Картка користувача'})).toBeNull();
  expect(call.mock.calls.some(([path])=>path==='/admin/users/user-id')).toBe(false);
  fireEvent.keyDown(screen.getByRole('button',{name:'Відкрити запис для коду 01923456'}),{key:'Enter'});
  expect(call.mock.calls.some(([path])=>path==='/admin/users/user-id')).toBe(false);
  fireEvent.click(screen.getByText(user.full_name));
  const card=within(await screen.findByRole('region',{name:'Картка користувача'}));
  expect(card.getByRole('heading',{name:'Користувач № 10001'})).toBeVisible();
  expect(card.getAllByRole('heading',{level:3}).map(heading=>heading.textContent)).toEqual([
    'Особисті дані','Доступ PRO','Рейтинг і навчання','Навчальна аналітика','Безпека та модерація',
  ]);
  expect(card.queryByRole('region',{name:'Модерація публічних імен'})).toBeNull();
  expect(card.queryByText('Схвалено')).toBeNull();
});

it('shows a clear fallback if an older API omits the assigned number',async()=>{
  const legacy={...user,user_number:undefined};
  call.mockImplementation(async path=>path.includes('?')?{items:[legacy],total:1,pages:1,offset:0,has_more:false}:legacy);
  render(<Harness/>);
  fireEvent.click(await screen.findByRole('row',{name:/Користувач №/}));
  expect(await screen.findByRole('heading',{name:'Картка користувача'})).toBeVisible();
  expect(screen.queryByText(/undefined/)).toBeNull();
});

it.each<[number,string]>([[1,'00001'],[2,'00002'],[3,'00003'],[9999,'09999'],[10000,'10000'],[100000,'100000']])(
  'displays user number %s as %s in the list and card without changing the account ID',async(number,formatted)=>{
    user={...user,user_number:number};
    render(<Harness/>);
    fireEvent.click(await screen.findByText(formatted));
    expect(await screen.findByRole('heading',{name:'Користувач № '+formatted})).toBeVisible();
    expect(call).toHaveBeenCalledWith('/admin/users/user-id');
    expect(user.id).toBe('user-id');
    expect(user.user_number).toBe(number);
    expect(call.mock.calls.every(([,method])=>!method||method==='GET')).toBe(true);
  });

it.each(['10001',initial.full_name,initial.email,'4','119'])('opens the card by clicking the %s cell',async value=>{
  render(<Harness/>);
  const row=within(await screen.findByRole('row',{name:/Користувач № 10001/}));
  fireEvent.click(row.getByText(value));
  expect(await screen.findByRole('region',{name:'Картка користувача'})).toBeVisible();
});

it.each(['Enter',' '])('opens the row from the keyboard with %s',async key=>{
  render(<Harness/>);
  const row=await screen.findByRole('row',{name:/Користувач № 10001/});
  expect(row).toHaveAttribute('tabindex','0');
  row.focus();fireEvent.keyDown(row,{key});
  expect(await screen.findByRole('region',{name:'Картка користувача'})).toBeVisible();
});

it('shows a neutral missing name and only flags accounts with a special status',async()=>{
  user={...user,full_name:''};
  const {unmount}=render(<Harness/>);
  let row=within(await screen.findByRole('row',{name:/Користувач № 10001/}));
  expect(row.getAllByRole('cell')[1]).toHaveTextContent('—');
  expect(row.queryByText('Активний')).toBeNull();
  expect(row.queryByText('Без імені')).toBeNull();
  unmount();user={...user,status:'blocked'};
  render(<Harness/>);
  row=within(await screen.findByRole('row',{name:/Користувач № 10001/}));
  expect(row.getByText('Заблокований')).toBeVisible();
});

it('renders total points in the public top without contacts or internal IDs',async()=>{
  vi.stubGlobal('fetch',vi.fn(async()=>Response.json({items:[{position:1,display_name:'Водійка',answered_unique:100,points:119}]})));
  render(<UserLeaderboard/>);
  expect(await screen.findByText('119')).toBeVisible();
  expect(screen.getByRole('columnheader',{name:'Балів'})).toBeVisible();
  expect(screen.queryByText('100')).toBeNull();
  expect(screen.queryByText('private@example.test')).toBeNull();
  expect(screen.queryByText('user-id')).toBeNull();
});
