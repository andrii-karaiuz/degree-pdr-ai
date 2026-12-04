import { fireEvent,render,screen,waitFor } from '@testing-library/react';
import { describe,it,expect,vi,beforeEach } from 'vitest';
import type { AccountAccess } from '../api';
import { accountCall } from '../accountApi';
import { InlineBuyer } from '../components/InlineBuyer';
import { AdminAccessActions } from '../components/AdminAccessActions';
import { AccessPagination } from '../components/AccessPagination';
import { AdminTableRow } from '../components/AdminTableRow';

vi.mock('../accountApi',()=>({accountCall:vi.fn()}));
vi.mock('../components/AdminConfirmation',()=>({AdminConfirmation:({onConfirmed}:{onConfirmed:(v:AccountAccess)=>void})=>
  <button onClick={()=>onConfirmed({authenticated:true,admin:true,recent_confirmation:true} as AccountAccess)}>Підтвердити особу</button>}));
const call=vi.mocked(accountCall);
const account={authenticated:true,admin:true,recent_confirmation:true} as AccountAccess;
beforeEach(()=>call.mockReset());

it('opens an access row from data and empty space while keeping nested controls independent',()=>{
  const open=vi.fn(),copy=vi.fn(),link=vi.fn();
  render(<table><tbody><AdminTableRow onOpen={open}>
    <td>0003</td><td><button onClick={copy}>Копіювати код</button></td>
    <td><InlineBuyer number={3} purchasedOn={null} onSaved={()=>{}}/></td>
    <td><a href="#user" onClick={link}>Користувач</a></td>
    <td><label><input type="checkbox"/>Вибрати запис</label></td>
  </AdminTableRow></tbody></table>);
  const row=screen.getByRole('row');
  fireEvent.click(screen.getByText('0003'));fireEvent.click(row);
  expect(open).toHaveBeenCalledTimes(2);open.mockClear();
  fireEvent.click(screen.getByRole('button',{name:'Копіювати код'}));expect(copy).toHaveBeenCalledOnce();
  fireEvent.click(screen.getByRole('link'));expect(link).toHaveBeenCalledOnce();
  fireEvent.click(screen.getByText('Вибрати запис'));expect(screen.getByRole('checkbox')).toBeChecked();
  fireEvent.click(screen.getByRole('button',{name:'Додати покупця до запису 3'}));
  fireEvent.change(screen.getByRole('textbox'),{target:{value:'Іван'}});
  fireEvent.keyDown(screen.getByRole('textbox'),{key:'Enter'});
  fireEvent.keyDown(screen.getByRole('button',{name:'Копіювати код'}),{key:' '});
  expect(open).not.toHaveBeenCalled();
  fireEvent.keyDown(row,{key:'Enter'});fireEvent.keyDown(row,{key:' '});
  expect(open).toHaveBeenCalledTimes(2);
});

describe('First buyer assignment',()=>{
  it('rejects blank names even if the form is submitted directly',async()=>{
    render(<InlineBuyer number={21} purchasedOn={null} onSaved={()=>{}}/>);
    fireEvent.click(screen.getByRole('button',{name:'Додати покупця до запису 21'}));
    const input=screen.getByRole('textbox');
    expect(screen.getByRole('button',{name:'Зберегти'})).toBeDisabled();
    fireEvent.change(input,{target:{value:'   '}});
    fireEvent.submit(input.closest('form')!);
    expect(call).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button',{name:'Скасувати введення імені'}));
    expect(screen.queryByRole('textbox')).toBeNull();
  });
  it('can cancel with Escape without saving',()=>{
    render(<InlineBuyer number={21} purchasedOn={null} onSaved={()=>{}}/>);
    fireEvent.click(screen.getByRole('button',{name:'Додати покупця до запису 21'}));
    const input=screen.getByRole('textbox');fireEvent.change(input,{target:{value:'Іван'}});
    fireEvent.keyDown(input,{key:'Escape'});
    expect(screen.queryByRole('textbox')).toBeNull();expect(call).not.toHaveBeenCalled();
  });
  it('saves only the initial buyer and preserves an existing purchase date',async()=>{
    call.mockResolvedValue({});const onSaved=vi.fn();
    render(<InlineBuyer number={21} purchasedOn="2020-01-02" onSaved={onSaved}/>);
    fireEvent.click(screen.getByRole('button',{name:'Додати покупця до запису 21'}));
    fireEvent.change(screen.getByRole('textbox'),{target:{value:' Іван Коваль '}});
    fireEvent.click(screen.getByRole('button',{name:'Зберегти'}));
    await waitFor(()=>expect(call).toHaveBeenCalledWith('/admin/students/21','PATCH',{
      full_name:'Іван Коваль',purchased_on:'2020-01-02',first_assignment:true}));
    await waitFor(()=>expect(onSaved).toHaveBeenCalledOnce());
  });
  it('edits a named buyer in the row without overwriting the purchase date',async()=>{
    call.mockResolvedValue({});
    render(<InlineBuyer number={21} buyer="Олена" purchasedOn="2020-01-02" onSaved={()=>{}}/>);
    fireEvent.click(screen.getByRole('button',{name:'Редагувати покупця запису 21'}));
    expect(screen.getByRole('textbox')).toHaveValue('Олена');
    fireEvent.change(screen.getByRole('textbox'),{target:{value:'Марія'}});
    fireEvent.click(screen.getByRole('button',{name:'Зберегти'}));
    await waitFor(()=>expect(call).toHaveBeenCalledWith('/admin/students/21','PATCH',{full_name:'Марія'}));
  });
});

describe('Access pagination',()=>{
  it('keeps navigation and page size together and sends the correct offsets',()=>{
    const onPage=vi.fn(),onSize=vi.fn();
    const {rerender}=render(<AccessPagination offset={0} count={10} total={87} pageSize={10} pages={9} hasMore loading={false} onPage={onPage} onSize={onSize}/>);
    expect(screen.getByText('Показано 1–10 із 87')).toBeVisible();
    expect(screen.getByText('Сторінка 1 із 9')).toBeVisible();
    expect(screen.getByRole('button',{name:'Назад'})).toBeDisabled();
    fireEvent.click(screen.getByRole('button',{name:'Далі'}));expect(onPage).toHaveBeenCalledWith(10);
    fireEvent.change(screen.getByLabelText('Записів на сторінці'),{target:{value:'25'}});expect(onSize).toHaveBeenCalledWith(25);
    rerender(<AccessPagination offset={80} count={7} total={87} pageSize={10} pages={9} hasMore={false} loading={false} onPage={onPage} onSize={onSize}/>);
    expect(screen.getByRole('button',{name:'Далі'})).toBeDisabled();
    fireEvent.click(screen.getByRole('button',{name:'Назад'}));expect(onPage).toHaveBeenCalledWith(70);
    expect(screen.getByText('Показано 81–87 із 87')).toBeVisible();
  });
});

describe('Bulk access actions',()=>{
  it('starts collapsed and toggles its controls without clearing the selector',()=>{
    render(<AdminAccessActions numbers={[]} onNumbers={()=>{}} account={account} onAccount={()=>{}} onDone={()=>{}}/>);
    expect(screen.queryByLabelText('Номери записів або діапазони')).toBeNull();
    const toggle=screen.getByRole('button',{name:'Масові дії'});
    fireEvent.click(toggle);
    fireEvent.change(screen.getByLabelText('Номери записів або діапазони'),{target:{value:'0001-0005'}});
    fireEvent.click(toggle);expect(screen.queryByLabelText('Номери записів або діапазони')).toBeNull();
    fireEvent.click(toggle);expect(screen.getByLabelText('Номери записів або діапазони')).toHaveValue('0001-0005');
    expect(call).not.toHaveBeenCalled();
  });
  it('shows why a record is ineligible and prevents execution',async()=>{
    call.mockResolvedValue({count:1,blocked_count:1,items:[{number:21,full_name:'Покупець',reason:'Є історія покупки'}],action:'delete',token:'test-token',phrase:'ПІДТВЕРДЖУЮ ВИДАЛЕННЯ'});
    render(<AdminAccessActions numbers={[21]} onNumbers={()=>{}} account={account} onAccount={()=>{}} onDone={()=>{}}/>);
    fireEvent.click(screen.getByRole('button',{name:'Масові дії · 1'}));
    fireEvent.click(screen.getByRole('button',{name:'Видалити'}));
    expect(await screen.findByText('Є історія покупки')).toBeVisible();
    expect(screen.getByRole('button',{name:'Виконати: Видалити'})).toBeDisabled();
  });
  it('combines checked records and ranges, previews them, and requires identity plus the phrase',async()=>{
    call.mockResolvedValue({count:3,items:[{number:21,full_name:'Іван'}],action:'delete',token:'test-token',phrase:'ПІДТВЕРДЖУЮ ВИДАЛЕННЯ'});
    render(<AdminAccessActions numbers={[21]} onNumbers={()=>{}} account={account} onAccount={()=>{}} onDone={()=>{}}/>);
    fireEvent.click(screen.getByRole('button',{name:'Масові дії · 1'}));
    fireEvent.change(screen.getByLabelText('Номери записів або діапазони'),{target:{value:'0023-0024'}});
    fireEvent.click(screen.getByRole('button',{name:'Видалити'}));
    expect(await screen.findByRole('heading',{name:'Видалити · 3 записів'})).toBeVisible();
    expect(call).toHaveBeenCalledWith('/admin/access-actions/preview','POST',{action:'delete',numbers:'0021,0023-0024',archived:false,status:'all'});
    const execute=screen.getByRole('button',{name:'Виконати: Видалити'});expect(execute).toBeDisabled();
    fireEvent.change(screen.getByLabelText('Перевірочна фраза доступів'),{target:{value:'ПІДТВЕРДЖУЮ ВИДАЛЕННЯ'}});
    expect(execute).toBeDisabled();fireEvent.click(screen.getByRole('button',{name:'Підтвердити особу'}));expect(execute).toBeEnabled();
    fireEvent.change(screen.getByLabelText('Номери записів або діапазони'),{target:{value:'0025'}});
    expect(screen.queryByRole('button',{name:'Виконати: Видалити'})).toBeNull();
  });
});
