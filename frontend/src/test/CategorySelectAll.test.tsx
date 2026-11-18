import { fireEvent,render,screen,within } from '@testing-library/react';
import { beforeEach,describe,expect,it,vi } from 'vitest';
import { CategorySettings } from '../components/CategorySettings';
import { CATEGORY_CODES } from '../types';

beforeEach(()=>{
 vi.stubGlobal('fetch',vi.fn(async()=>({ok:true,json:async()=>CATEGORY_CODES.map(code=>({code,topic_count:1,question_count:20}))} as Response)));
});
const categoryInputs=()=>within(screen.getByRole('group',{name:'Категорії водійських прав'})).getAllByRole('checkbox');

describe('Category heading select-all checkbox',()=>{
 it('selects all fourteen, clears all, updates the tooltip and saves only on explicit Save',()=>{
  const save=vi.fn();render(<CategorySettings selected={[]} onSave={save} storageWarning="" initialEditing/>);
  const master=screen.getByRole('checkbox',{name:'Обрати всі категорії'});
  expect(master).not.toBeChecked();expect(master).not.toBePartiallyChecked();expect(categoryInputs()).toHaveLength(14);
  expect(master.closest('label')).toHaveAttribute('title','Обрати всі категорії');
  fireEvent.click(master);expect(master).toBeChecked();expect(master).not.toBePartiallyChecked();
  expect(categoryInputs().every(i=>(i as HTMLInputElement).checked)).toBe(true);
  expect(screen.getByRole('checkbox',{name:'Скасувати вибір усіх'}).closest('label')).toHaveAttribute('title','Скасувати вибір усіх');
  expect(save).not.toHaveBeenCalled();fireEvent.click(screen.getByRole('button',{name:'Зберегти вибір'}));expect(save).toHaveBeenLastCalledWith([...CATEGORY_CODES]);
  fireEvent.click(master);expect(master).not.toBeChecked();expect(categoryInputs().every(i=>!(i as HTMLInputElement).checked)).toBe(true);
  fireEvent.click(screen.getByRole('button',{name:'Зберегти вибір'}));expect(save).toHaveBeenLastCalledWith([]);
  expect(screen.queryByRole('button',{name:'Обрати всі'})).not.toBeInTheDocument();expect(screen.queryByRole('button',{name:'Скасувати вибір усіх'})).not.toBeInTheDocument();
 });
 it('tracks manual changes through none, mixed, all, mixed and none',()=>{
  render(<CategorySettings selected={[]} onSave={vi.fn()} storageWarning="" initialEditing/>);
  const master=screen.getByRole('checkbox',{name:'Обрати всі категорії'});
  fireEvent.click(screen.getByRole('checkbox',{name:'Категорія B'}));expect(master).toBePartiallyChecked();expect(master).not.toBeChecked();
  fireEvent.click(master);expect(master).toBeChecked();expect(master).not.toBePartiallyChecked();
  fireEvent.click(screen.getByRole('checkbox',{name:'Категорія D'}));expect(master).toBePartiallyChecked();
  for(const input of categoryInputs())if((input as HTMLInputElement).checked)fireEvent.click(input);
  expect(master).not.toBeChecked();expect(master).not.toBePartiallyChecked();
 });
 it('starts mixed for a saved subset and Cancel does not save the draft',()=>{
  const save=vi.fn(),back=vi.fn();render(<CategorySettings selected={['B','D']} onSave={save} storageWarning="" initialEditing onBack={back}/>);
  expect(screen.getByRole('checkbox',{name:'Обрати всі категорії'})).toBePartiallyChecked();
  fireEvent.click(screen.getByRole('checkbox',{name:'Обрати всі категорії'}));fireEvent.click(screen.getByRole('button',{name:'Скасувати'}));
  expect(back).toHaveBeenCalledOnce();expect(save).not.toHaveBeenCalled();
 });
 it('places the master in the heading and restores it when editing is reopened',()=>{
  render(<CategorySettings selected={CATEGORY_CODES.slice()} onSave={vi.fn()} storageWarning=""/>);
  fireEvent.click(screen.getByRole('button',{name:/Вибір категорії/}));
  const master=screen.getByRole('checkbox',{name:'Скасувати вибір усіх'});
  expect(document.querySelector('.category-heading')).toContainElement(master);expect(master).toBeChecked();
  fireEvent.click(master);fireEvent.click(screen.getByRole('button',{name:'Скасувати'}));
  fireEvent.click(screen.getByRole('button',{name:/Вибір категорії/}));expect(screen.getByRole('checkbox',{name:'Скасувати вибір усіх'})).toBeChecked();
 });
});
