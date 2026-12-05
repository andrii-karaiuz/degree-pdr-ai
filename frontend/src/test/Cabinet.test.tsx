import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import type { AccountAccess } from '../api';
import { AccountSettings } from '../components/AccountSettings';
import { AccountDeletion } from '../components/AccountDeletion';
import { UserLeaderboard } from '../components/UserLeaderboard';
import App from '../App';
import { DEFAULT_PREFERENCES } from '../preferences';

let account:AccountAccess;
let failVisibility=false;
beforeEach(()=>{
  history.replaceState({},'','/');failVisibility=false;
  account={authenticated:true,login:'private@example.test',email:'private@example.test',first_name:'Дарина',last_name:'Бондар',
    admin:false,school_access:false,device_limit:3,has_password:true,providers:['email'],leaderboard_visible:true,leaderboard_mode:'nickname'};
  vi.stubGlobal('fetch',vi.fn(async(url:string,init?:RequestInit)=>{
    if(url==='/api/session')return Response.json({csrf_token:'fixture',account});
    if(url==='/api/account')return Response.json(account);
    if(url==='/api/account/methods')return Response.json({email:true,phone:false,google:false,
      registration_terms:{version:'local-v1',controller:'',contact:'',retention:''}});
    if(url==='/api/account/leaderboard'){
      const display_name=account.leaderboard_mode==='name'?[account.first_name,account.last_name].join(' '):
        account.leaderboard_mode==='nickname'?account.nickname:undefined;
      return Response.json({items:display_name?[{position:1,display_name,answered_unique:12,points:12}]:[]});
    }
    if(url==='/api/account/leaderboard-mode'){
      if(failVisibility)return Response.json({detail:'Спробуйте ще раз'},{status:409});
      const body=JSON.parse(String(init?.body));expect(init?.headers).toMatchObject({'X-CSRF-Token':'fixture'});
      expect(Object.keys(body)).toEqual(['leaderboard_mode']);account={...account,...body,leaderboard_visible:body.leaderboard_mode!=='hidden'};return Response.json(body);
    }
    if(url==='/api/account/profile'){account={...account,...JSON.parse(String(init?.body))};return Response.json(account);}
    if(url==='/api/account/deletion/prepare')return Response.json({id:'prepared',token:'t'.repeat(43)});
    if(url==='/api/account/confirm/password'){account={...account,recent_confirmation:true};return Response.json({confirmed:true});}
    if(url==='/api/account/deletion/confirm')return Response.json({deleted:true});
    throw new Error('Unexpected cabinet fixture '+url);
  }));
});

it('persists the three privacy modes and refreshes the public ranking',async()=>{
  account.nickname='RoadUser';
  let view=render(<AccountSettings><UserLeaderboard/></AccountSettings>);
  const visibility=await screen.findByRole('combobox',{name:'Відображення в рейтингу'});
  expect(visibility).toHaveValue('nickname');
  const top=within(screen.getByRole('region',{name:'Топ користувачів'}));
  expect(await top.findByText('RoadUser')).toBeVisible();
  fireEvent.change(visibility,{target:{value:'name'}});
  await waitFor(()=>expect(visibility).toHaveValue('name'));
  expect(await top.findByText('Дарина Бондар')).toBeVisible();
  expect(top.queryByText('private@example.test')).toBeNull();
  fireEvent.change(visibility,{target:{value:'hidden'}});
  await waitFor(()=>expect(visibility).toHaveValue('hidden'));
  expect(await top.findByText(/Поки немає учасників/)).toBeVisible();
  expect(within(screen.getByRole('region',{name:'Участь у рейтингу'})).getByRole('status'))
    .toHaveTextContent('Налаштування рейтингу збережено');
  expect(visibility).toHaveAccessibleDescription(/Навчальна статистика зберігається/);
  view.unmount();view=render(<AccountSettings><UserLeaderboard/></AccountSettings>);
  const restored=await screen.findByRole('combobox',{name:'Відображення в рейтингу'});
  expect(restored).toHaveValue('hidden');
  fireEvent.change(restored,{target:{value:'nickname'}});
  expect(await within(screen.getByRole('region',{name:'Топ користувачів'})).findByText('12')).toBeVisible();
});

it('keeps the saved visibility when the server rejects a change',async()=>{
  failVisibility=true;render(<AccountSettings/>);
  const visibility=await screen.findByRole('combobox',{name:'Відображення в рейтингу'});
  fireEvent.change(visibility,{target:{value:'hidden'}});
  expect(await screen.findByRole('alert')).toHaveTextContent('Спробуйте ще раз');
  expect(visibility).toHaveValue('nickname');expect(account.leaderboard_mode).toBe('nickname');
});

it('places all three ranking modes in the third settings block',async()=>{
  history.replaceState({},'','/#parameters/settings');
  const original=vi.mocked(fetch).getMockImplementation()!;
  vi.mocked(fetch).mockImplementation((url,init)=>{
    const path=String(url).split('?')[0];
    if(path==='/api/me/preferences')return Promise.resolve(Response.json({...DEFAULT_PREFERENCES,categories:['B'],initialized:true}));
    if(path==='/api/me/topics')return Promise.resolve(Response.json([]));
    if(path==='/api/me/statistics')return Promise.resolve(Response.json({overall:{},selected:null}));
    if(path==='/api/me/progress/reset-status')return Promise.resolve(Response.json({active_sessions:[],preview:{}}));
    return original(url,init);
  });
  render(<App initialAccount={account}/>);
  const ranking=await screen.findByRole('region',{name:'Участь у рейтингу'});
  const settings=ranking.closest('.cabinet-settings')!;
  expect([...settings.querySelectorAll(':scope > .cabinet-setting-group')].map(group=>group.querySelector('h2')?.textContent??group.getAttribute('aria-label')))
    .toEqual(['Тестування','Оформлення','Участь у рейтингу','Сповіщення','Керування даними']);
  const visibility=within(ranking).getByRole('combobox',{name:'Відображення в рейтингу'});
  expect(within(visibility).getAllByRole('option').map(option=>option.textContent)).toEqual(['Ім’я та прізвище','Псевдонім','Не показувати мене']);
  for(const value of ['name','nickname','hidden']){
    fireEvent.change(visibility,{target:{value}});await waitFor(()=>expect(visibility).toHaveValue(value));
  }
});

it.each([true,false])('keeps email read-only without edit controls when email delivery is %s',async email=>{
  account={...account,email_verified:true,recent_confirmation:true};
  const original=vi.mocked(fetch).getMockImplementation()!;
  vi.mocked(fetch).mockImplementation((url,init)=>{
    if(url==='/api/account/methods')return Promise.resolve(Response.json({email,phone:false,google:false}));
    if(url==='/api/account/identities')return Promise.resolve(Response.json([{provider:'email',address:account.email}]));
    return original(url,init);
  });
  render(<AccountSettings page="profile"/>);
  const field=await screen.findByLabelText(/^Email(?: \*)?$/);
  expect(field).toHaveValue('private@example.test');expect(field).toHaveAttribute('readonly');
  expect(field.closest('label')?.nextElementSibling).toHaveTextContent('Номер телефону');
  expect(screen.queryByRole('button',{name:'Змінити email'})).toBeNull();
  expect(screen.queryByText(/Зміна email стане доступною/)).toBeNull();
  fireEvent.click(await screen.findByRole('button',{name:'Змінити пароль'}));
  expect(await screen.findByRole('region',{name:'Безпека акаунта'})).toBeVisible();
  expect(screen.queryByText('Особу підтверджено на 5 хвилин.')).toBeNull();
  expect(screen.queryByRole('button',{name:'Створити резервні ключі'})).toBeNull();
  expect(screen.queryByRole('button',{name:'Прив’язати email'})).toBeNull();
  expect(screen.getAllByLabelText(/^Email(?: \*)?$/)).toHaveLength(1);
});

it('requests password change from the signed-in profile and resends after the countdown',async()=>{
  account={...account,phone:'+380501234567'};
  const original=vi.mocked(fetch).getMockImplementation()!;
  let sent=0;
  vi.mocked(fetch).mockImplementation((url,init)=>{
    if(url==='/api/account/methods')return Promise.resolve(Response.json({email:false,phone:false,google:false,email_auth:'public'}));
    if(url==='/api/account/email/legacy')return Promise.resolve(Response.json({eligible:true,verified:true}));
    if(url==='/api/account/email/change-password'){
      expect(init?.method).toBe('POST');expect(init?.body).toBeUndefined();
      expect(init?.headers).toMatchObject({'X-CSRF-Token':'fixture'});
      sent++;
      return Promise.resolve(Response.json({status:'accepted',resend_after:60}));
    }
    return original(url,init);
  });
  render(<AccountSettings page="profile"/>);
  const changePassword=await screen.findByRole('button',{name:'Змінити пароль'});
  expect(screen.queryByText('Електронну пошту підтверджено.')).toBeNull();
  expect(screen.queryByText(/SMS-провайдер/)).toBeNull();
  const phone=screen.getByLabelText('Номер телефону');
  const save=screen.getByRole('button',{name:'Зберегти номер телефону'});
  expect(save).toBeDisabled();
  expect(changePassword.closest('form')).toBeNull();
  fireEvent.change(phone,{target:{value:'050 123 45 67'}});
  expect(save).toBeDisabled();
  fireEvent.change(phone,{target:{value:'067'}});
  expect(save).toBeDisabled();
  fireEvent.change(phone,{target:{value:'0671234567'}});
  expect(phone).toHaveValue('671234567');
  expect(save).toBeEnabled();
  expect(screen.queryByRole('button',{name:'Підтвердити номер'})).toBeNull();
  fireEvent.click(save);
  expect(await screen.findByText('Номер телефону збережено')).toBeVisible();
  expect(save).toBeDisabled();
  expect(account.phone).toBe('+380671234567');
  fireEvent.change(phone,{target:{value:''}});
  expect(save).toBeEnabled();
  fireEvent.click(save);
  await waitFor(()=>expect(account.phone).toBe(''));
  expect(save).toBeDisabled();
  const now=Date.now();
  const clock=vi.spyOn(Date,'now').mockReturnValue(now);
  try{
    fireEvent.click(changePassword);
    expect(await screen.findByText(/Лист із посиланням для зміни пароля надіслано/)).toBeVisible();
    expect(await screen.findByRole('button',{name:/Надіслати повторно через/})).toBeDisabled();
    clock.mockReturnValue(now+61_000);
    fireEvent.click(await screen.findByRole('button',{name:'Надіслати лист повторно'},{timeout:3000}));
    await waitFor(()=>expect(sent).toBe(2));
  }finally{clock.mockRestore();}
  expect(screen.queryByRole('region',{name:'Безпека акаунта'})).toBeNull();
});

it('still verifies a new phone number after identity confirmation without changing email',async()=>{
  account={...account,phone:'+380501234567',phone_verified:true,email_verified:true};
  const original=vi.mocked(fetch).getMockImplementation()!;
  vi.mocked(fetch).mockImplementation((url,init)=>{
    if(url==='/api/account/methods')return Promise.resolve(Response.json({email:true,phone:true,google:false}));
    if(url==='/api/account/identities')return Promise.resolve(Response.json([{provider:'email',address:account.email},{provider:'phone',address:account.phone}]));
    if(url==='/api/account/challenge'){
      expect(JSON.parse(String(init?.body))).toEqual({channel:'phone',purpose:'link',destination:'+380671234567'});
      return Promise.resolve(Response.json({id:'phone-fixture'}));
    }
    if(url==='/api/account/challenge/verify'){
      expect(JSON.parse(String(init?.body))).toEqual({id:'phone-fixture',code:'12345678',password:null});
      account={...account,phone:'+380671234567'};
      return Promise.resolve(Response.json({verified:true}));
    }
    return original(url,init);
  });
  await act(async()=>{render(<AccountSettings page="profile"/>);});
  const profile=within(await screen.findByRole('region',{name:'Особисті дані'}));
  const phone=profile.getByLabelText('Номер телефону');
  expect(phone.closest('label')).toHaveTextContent('+380');
  fireEvent.change(phone,{target:{value:'067 123-45-67'}});
  expect(phone).toHaveValue('671234567');
  fireEvent.click(profile.getByRole('button',{name:'Підтвердити номер'}));
  const identity=within(await screen.findByRole('region',{name:'Підтвердження особи'}));
  fireEvent.change(identity.getByLabelText('Поточний пароль'),{target:{value:'Synthetic password 123'}});
  fireEvent.click(identity.getByRole('button',{name:'Підтвердити особу'}));
  fireEvent.change(await profile.findByLabelText('SMS-код'),{target:{value:'12345678'}});
  expect(account.phone).toBe('+380501234567');
  expect(profile.queryByText('Підтверджено',{exact:true})).toBeNull();
  fireEvent.click(profile.getByRole('button',{name:'Підтвердити SMS-код'}));
  await waitFor(()=>expect(profile.getByText('Підтверджено',{exact:true})).toBeVisible());
  expect(phone).toHaveValue('671234567');
  expect(profile.getByLabelText(/^Email(?: \*)?$/)).toHaveValue('private@example.test');
  expect(profile.getByText('Підтверджено',{exact:true})).toBeVisible();
});

it('updates the name and avatar initials after saving without changing access',async()=>{
  account.leaderboard_mode='name';
  await act(async()=>{render(<AccountSettings progress={25}><UserLeaderboard/></AccountSettings>);});
  expect(await screen.findByText('ДБ')).toBeVisible();

  const profile=within(screen.getByRole('region',{name:'Особисті дані'}));
  const firstName=profile.getByLabelText(/^Ім’я(?: \*)?$/);
  const lastName=profile.getByLabelText(/^Прізвище(?: \*)?$/);
  expect(firstName.closest('label')).toHaveTextContent('Ім’я *');
  expect(lastName.closest('label')).toHaveTextContent('Прізвище *');
  expect(profile.getByLabelText(/^Email(?: \*)?$/).closest('label')).toHaveTextContent('Email *');
  for(const label of ['По батькові','Псевдонім']){
    const input=profile.getByLabelText(label);
    expect(input).not.toBeRequired();
    expect(input.closest('label')?.firstElementChild).toHaveTextContent(new RegExp('^'+label+'$'));
  }
  expect(profile.getByLabelText('Номер телефону')).not.toBeRequired();
  expect(profile.queryByText(/необов’язково/i)).toBeNull();
  fireEvent.change(firstName,{target:{value:'Марія'}});
  fireEvent.change(lastName,{target:{value:'Коваль'}});
  fireEvent.click(screen.getByRole('button',{name:'Зберегти особисті дані'}));
  expect(await screen.findByText('МК')).toBeVisible();expect(document.querySelector('.cabinet-name')).toHaveTextContent('Марія Коваль');
  expect(document.querySelector('.progress-avatar-value')).toHaveAttribute('stroke-dasharray','25 100');
  expect(account.school_access).toBe(false);expect(account.leaderboard_visible).toBe(true);
  expect(await within(screen.getByRole('region',{name:'Топ користувачів'})).findByText('Марія Коваль')).toBeVisible();
});

it('anchors server moderation feedback to its profile field',async()=>{
  const original=vi.mocked(fetch).getMockImplementation()!;
  vi.mocked(fetch).mockImplementation((url,init)=>url==='/api/account/profile'
    ?Promise.resolve(Response.json({detail:'Перевірте виділені поля',
        fields:{nickname:'Введіть інший псевдонім.'}},{status:422}))
    :original(url,init));
  render(<AccountSettings page="profile"/>);
  const nickname=await screen.findByLabelText('Псевдонім');
  fireEvent.change(nickname,{target:{value:'RoadLearner'}});
  fireEvent.click(screen.getByRole('button',{name:'Зберегти особисті дані'}));
  expect(await within(nickname.closest('label')!).findByRole('alert')).toHaveTextContent('Введіть інший псевдонім.');
  expect(nickname).toHaveAccessibleDescription('Введіть інший псевдонім. Від 4 до 20 латинських літер');
  expect(nickname).toHaveAttribute('aria-invalid','true');
  expect(screen.queryByText('Особисті дані збережено',{exact:true})).toBeNull();
  fireEvent.change(nickname,{target:{value:'NewRoadLearner'}});
  expect(nickname).not.toHaveAttribute('aria-invalid');
});

it('validates new nicknames and still saves other profile fields with a legacy nickname',async()=>{
  account={...account,nickname:'СтарийВодій',nickname_change_required:true};
  render(<AccountSettings page="profile"/>);
  const nickname=await screen.findByLabelText('Псевдонім');
  const save=screen.getByRole('button',{name:'Зберегти особисті дані'});
  expect(nickname).toHaveValue('СтарийВодій');
  expect(nickname).toHaveAccessibleDescription(/Змініть псевдонім.*Від 4 до 20 латинських літер/);
  for(const invalid of ['Rоad','Fuuck','Abcdefghijklmnopqrstu']){
    fireEvent.change(nickname,{target:{value:invalid}});
    fireEvent.click(save);
    expect(within(nickname.closest('label')!).getByRole('alert')).toBeVisible();
  }
  expect(vi.mocked(fetch).mock.calls.some(([url])=>url==='/api/account/profile')).toBe(false);
  fireEvent.change(nickname,{target:{value:'СтарийВодій'}});
  fireEvent.change(screen.getByLabelText(/^Прізвище(?: \*)?$/),{target:{value:'Коваль'}});
  fireEvent.click(save);
  await waitFor(()=>expect(account.last_name).toBe('Коваль'));
  const request=vi.mocked(fetch).mock.calls.find(([url])=>url==='/api/account/profile');
  expect(JSON.parse(String(request?.[1]?.body))).not.toHaveProperty('nickname');
  expect(account.nickname).toBe('СтарийВодій');
});

it('opens registration after Google requests the names for a new member',async()=>{
  account={...account,authenticated:false};
  history.replaceState({},'','/#parameters?google=register');
  render(<AccountSettings/>);
  expect(await screen.findByRole('heading',{name:'Реєстрація'})).toBeVisible();
  expect(await screen.findByLabelText(/^Ім’я(?: \*)?$/)).toBeVisible();
  expect(screen.getByRole('status')).toHaveTextContent('Для нового акаунта');
  expect(location.hash).toBe('#parameters');
});

it('requires only the first and last names and offers optional school code during registration',async()=>{
  account={...account,authenticated:false};render(<AccountSettings/>);
  fireEvent.click(await screen.findByRole('button',{name:'Зареєструватися'}));
  expect(await screen.findByLabelText('По батькові',{exact:true})).not.toBeRequired();
  expect(screen.getByLabelText(/^Код автошколи/)).not.toBeRequired();
  expect(screen.queryByText(/У публічному рейтингу/)).toBeNull();
  expect(screen.getByLabelText(/^Ім’я(?: \*)?$/)).toHaveAttribute('required');
  expect(screen.getByLabelText(/^Прізвище(?: \*)?$/)).toHaveAttribute('required');
  expect(screen.getByRole('button',{name:'Надіслати код'})).toBeDisabled();
});

it('opens the terms separately and requires their acceptance to send a registration code',async()=>{
  account={...account,authenticated:false};
  const original=vi.mocked(fetch).getMockImplementation()!;
  vi.mocked(fetch).mockImplementation((url,init)=>{
    if(url==='/api/account/challenge'){
      expect(JSON.parse(String(init?.body))).toMatchObject({purpose:'register',terms_version:'local-v1'});
      return Promise.resolve(Response.json({id:'terms-challenge'}));
    }
    return original(url,init);
  });
  render(<AccountSettings/>);
  fireEvent.click(await screen.findByRole('button',{name:'Зареєструватися'}));
  for(const [label,value] of [[/^Ім’я/,'Олена'],[/^Прізвище/,'Коваль'],[/^Email/,'terms@example.test'],
    [/^Пароль(?: \*)?$/,'Synthetic password 1'],[/^Повторіть пароль/,'Synthetic password 1']] as const){
    fireEvent.change(screen.getByLabelText(label),{target:{value}});
  }
  const terms=screen.getByRole('checkbox',{name:'Погоджуюся з умовами користування та обробки даних'});
  const send=screen.getByRole('button',{name:'Надіслати код'});
  expect(terms).not.toBeChecked();
  expect(send).toBeDisabled();
  fireEvent.click(screen.getByRole('link',{name:'умовами користування та обробки даних'}));
  const dialog=screen.getByRole('dialog',{name:'Умови користування та обробки даних'});
  expect(dialog).toHaveTextContent('Версія local-v1');
  fireEvent.click(within(dialog).getByRole('button',{name:'Закрити'}));
  expect(terms).not.toBeChecked();
  expect(send).toBeDisabled();
  fireEvent.click(terms);
  expect(send).toBeEnabled();
  fireEvent.click(send);
  expect(await screen.findByLabelText('Код підтвердження')).toBeVisible();
});

it.each([{admin:true,school_access:true,status:'Адміністратор'},{admin:false,school_access:true,status:'PRO активний'}])('shows the correct access state for $status',async value=>{
  account={...account,...value};render(<AccountSettings onAdmin={vi.fn()}/>);
  expect(await screen.findByText(value.status,{selector:'.account-badge'})).toBeVisible();
  expect(screen.queryByRole('button',{name:'Активувати'})).toBeNull();
  expect(screen.queryByRole('button',{name:'Купити · 648 ₴'})).toBeNull();
  if(value.admin)expect(screen.getByRole('button',{name:'Адмінпанель'})).toBeVisible();
});

it('requires a fresh identity check and exact phrase after opening the deletion screen',async()=>{
  const deleted=vi.fn();render(<AccountDeletion account={account} onDeleted={deleted}/>);
  fireEvent.click(screen.getByRole('button',{name:'Видалити акаунт'}));
  const dialog=within(await screen.findByRole('dialog'));
  const remove=dialog.getByRole('button',{name:'Видалити акаунт'});
  expect(dialog.getByText('Цю дію неможливо скасувати.')).toBeVisible();
  expect(dialog.queryByText(/Єдиного адміністратора видалити не можна/)).toBeNull();
  expect(remove).toBeDisabled();expect(deleted).not.toHaveBeenCalled();
  fireEvent.change(await dialog.findByLabelText('Поточний пароль'),{target:{value:'A synthetic password 1'}});
  fireEvent.click(dialog.getByRole('button',{name:'Підтвердити особу'}));
  await dialog.findByText('Особу повторно підтверджено.');expect(remove).toBeDisabled();
  fireEvent.change(dialog.getByLabelText('Для підтвердження введіть ВИДАЛИТИ'),{target:{value:'ВИДАЛИТИ'}});
  expect(remove).toBeEnabled();expect(deleted).not.toHaveBeenCalled();
  fireEvent.click(remove);await waitFor(()=>expect(deleted).toHaveBeenCalledTimes(1));
});

it('shows the sole administrator warning only after the server rejects that account deletion',async()=>{
  account={...account,admin:true};
  const original=vi.mocked(fetch).getMockImplementation()!;
  vi.mocked(fetch).mockImplementation((url,init)=>url==='/api/account/deletion/confirm'
    ?Promise.resolve(Response.json({detail:'Спочатку призначте іншого адміністратора'},{status:409}))
    :original(url,init));
  const deleted=vi.fn();render(<AccountDeletion account={account} onDeleted={deleted}/>);
  fireEvent.click(screen.getByRole('button',{name:'Видалити акаунт'}));
  const dialog=within(await screen.findByRole('dialog'));
  expect(dialog.queryByText(/Єдиного адміністратора видалити не можна/)).toBeNull();
  fireEvent.change(await dialog.findByLabelText('Поточний пароль'),{target:{value:'A synthetic password 1'}});
  fireEvent.click(dialog.getByRole('button',{name:'Підтвердити особу'}));
  await dialog.findByText('Особу повторно підтверджено.');
  fireEvent.change(dialog.getByLabelText('Для підтвердження введіть ВИДАЛИТИ'),{target:{value:'ВИДАЛИТИ'}});
  fireEvent.click(dialog.getByRole('button',{name:'Видалити акаунт'}));
  expect(await dialog.findByRole('alert')).toHaveTextContent('Єдиного адміністратора видалити не можна. Спочатку призначте іншого адміністратора');
  expect(deleted).not.toHaveBeenCalled();
});

it('creates and edits the optional nickname in personal data',async()=>{
  await act(async()=>{render(<AccountSettings/>);});
  const field=await screen.findByLabelText('Псевдонім',{exact:true});
  expect(screen.getByRole('link',{name:'«Особисті дані»'})).toHaveAttribute('href','#parameters/profile');
  fireEvent.change(field,{target:{value:'RoadLearner'}});
  const save=screen.getByRole('button',{name:'Зберегти особисті дані'});
  fireEvent.click(save);
  expect(await screen.findByText('Особисті дані збережено',{exact:true})).toBeVisible();
  expect(account.nickname).toBe('RoadLearner');
  fireEvent.change(field,{target:{value:'RoadLearnerTwo'}});
  await waitFor(()=>expect(save).toBeEnabled());
  fireEvent.click(save);
  await waitFor(()=>expect(account.nickname).toBe('RoadLearnerTwo'));
  expect(account.first_name).toBe('Дарина');expect(account.leaderboard_visible).toBe(true);
});

it('refreshes a single profile success toast and dismisses it automatically',async()=>{
  render(<AccountSettings page="profile"/>);
  const profile=within(await screen.findByRole('region',{name:'Особисті дані'}));
  const save=profile.getByRole('button',{name:'Зберегти особисті дані'});
  const message='Особисті дані збережено';
  expect(profile.queryByText(message)).toBeNull();
  vi.useFakeTimers();
  try{
    await act(async()=>{fireEvent.click(save);});
    const toast=profile.getByRole('status');
    expect(toast).toHaveTextContent(message);
    expect(toast.closest('form')).toBeNull();
    act(()=>vi.advanceTimersByTime(3000));
    await act(async()=>{fireEvent.click(save);});
    expect(profile.getAllByText(message,{exact:true})).toHaveLength(1);
    act(()=>vi.advanceTimersByTime(3000));
    expect(toast).toHaveTextContent(message);
    act(()=>vi.advanceTimersByTime(1000));
    expect(toast).toBeEmptyDOMElement();
  }finally{vi.useRealTimers();}
});
