import { useState } from 'react';
import { fireEvent, render, screen, within } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { PasswordField } from '../components/AccountPasswordField';

it('shows the current visibility while preserving the password, focus, action label and form',()=>{
  const submit=vi.fn(event=>event.preventDefault());
  function Form(){
    const [password,setPassword]=useState('');
    return <form onSubmit={submit}>
      <PasswordField label="Пароль" value={password} onChange={setPassword} autoComplete="current-password"/>
    </form>;
  }
  render(<Form/>);
  const input=screen.getByLabelText('Пароль');
  fireEvent.change(input,{target:{value:'Введений пароль 123'}});
  input.focus();
  const toggle=screen.getByRole('button',{name:'Показати пароль'});
  expect(input).toHaveAttribute('type','password');
  expect(toggle).toHaveAttribute('aria-controls',input.id);
  expect(toggle.querySelector('svg')).toHaveClass('lucide-eye-off');

  for(const [type,action,icon] of [
    ['text','Приховати пароль','lucide-eye'],
    ['password','Показати пароль','lucide-eye-off'],
    ['text','Приховати пароль','lucide-eye'],
    ['password','Показати пароль','lucide-eye-off'],
  ]){
    expect(fireEvent.pointerDown(toggle,{pointerType:'mouse',button:0})).toBe(false);
    fireEvent.click(toggle);
    expect(input).toHaveAttribute('type',type);
    expect(input).toHaveValue('Введений пароль 123');
    expect(input).toHaveFocus();
    expect(toggle).toHaveAccessibleName(action);
    expect(toggle.querySelector('svg')).toHaveClass(icon);
    expect(submit).not.toHaveBeenCalled();
  }

  // Keyboard users keep focus on the button when activating it.
  toggle.focus();
  fireEvent.click(toggle);
  expect(toggle).toHaveFocus();
  expect(input).toHaveAttribute('type','text');
  expect(input).toHaveValue('Введений пароль 123');
  expect(submit).not.toHaveBeenCalled();
});

it('keeps visibility independent for the password, repeated password and recovery key',()=>{
  const onChange=vi.fn();
  render(<>
    <PasswordField label="Пароль" value="Пароль 123456" onChange={onChange}/>
    <PasswordField label="Повторіть пароль" value="Пароль 123456" onChange={onChange}
      secretName="повторний пароль" showRequirements={false}/>
    <PasswordField label="Ключ відновлення" value="резервний ключ" onChange={onChange}
      secretName="ключ відновлення" autoComplete="off"/>
  </>);
  for(const label of ['Повторіть пароль','Ключ відновлення','Пароль']){
    const input=screen.getByLabelText(label,{exact:true});
    const field=within(input.closest('.account-password') as HTMLElement);
    fireEvent.click(field.getByRole('button'));
    expect(input).toHaveAttribute('type','text');
    expect(field.getByRole('button').querySelector('svg')).toHaveClass('lucide-eye');
    for(const other of document.querySelectorAll('.account-password input')){
      if(other!==input)expect(other).toHaveAttribute('type','password');
    }
    fireEvent.click(field.getByRole('button'));
    expect(input).toHaveAttribute('type','password');
    expect(field.getByRole('button').querySelector('svg')).toHaveClass('lucide-eye-off');
  }
  expect(onChange).not.toHaveBeenCalled();
});

it('shows neutral, invalid and valid email-link requirements at the length boundaries',()=>{
  const field=(value:string)=><PasswordField label="Пароль" value={value} onChange={()=>{}} emailLinkRequirements/>;
  const {rerender}=render(field(''));
  const lengthRule=screen.getByText('Від 8 до 128 символів').closest('li');
  const digitRule=screen.getByText('Принаймні одна цифра').closest('li');
  expect(screen.getAllByRole('listitem')).toHaveLength(2);
  expect(lengthRule).toHaveAttribute('data-state','empty');
  expect(digitRule).toHaveAttribute('data-state','empty');
  rerender(field('ї'.repeat(7)));
  expect(lengthRule).toHaveAttribute('data-state','invalid');
  expect(digitRule).toHaveAttribute('data-state','invalid');
  expect(lengthRule?.querySelector('svg')).toHaveClass('lucide-circle-x');
  rerender(field('12345678'));
  expect(lengthRule).toHaveAttribute('data-state','valid');
  expect(digitRule).toHaveAttribute('data-state','valid');
  expect(lengthRule?.querySelector('svg')).toHaveClass('lucide-check');
  rerender(field('ї'.repeat(126)+' 1'));
  expect(lengthRule).toHaveAttribute('data-state','valid');
  rerender(field('ї'.repeat(128)+'1'));
  expect(lengthRule).toHaveAttribute('data-state','invalid');
});
