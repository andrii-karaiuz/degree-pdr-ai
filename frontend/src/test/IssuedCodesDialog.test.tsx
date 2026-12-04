import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { IssuedCodesDialog } from '../components/IssuedCodesDialog';

afterEach(()=>vi.unstubAllGlobals());

describe('New access codes',()=>{
  it('separates the student number from the secret and copies the exact eight digits',async()=>{
    const writeText=vi.fn().mockResolvedValue(undefined);
    vi.stubGlobal('navigator',{clipboard:{writeText}});
    const onClose=vi.fn();
    render(<IssuedCodesDialog items={[{number:1,code:'01234567',full_name:'Олена Коваль'}]} onClose={onClose}/>);
    const dialog=screen.getByRole('dialog',{name:'Код доступу'});
    expect(within(dialog).getByText('Учень 0001 · Олена Коваль')).toBeVisible();
    expect(within(dialog).getByText('01234567')).toBeVisible();
    fireEvent.click(within(dialog).getByRole('button',{name:'Копіювати код'}));
    await waitFor(()=>expect(writeText).toHaveBeenCalledWith('01234567'));
    expect(await within(dialog).findByRole('status')).toHaveTextContent('Код скопійовано');
    expect(dialog).toHaveTextContent('Передайте цей код учню для активації доступу в Параметрах');
    fireEvent.click(within(dialog).getByRole('button',{name:'Готово'}));
    expect(onClose).toHaveBeenCalledOnce();
  });

  it('shows a table for a batch and can copy each code separately or the whole batch',async()=>{
    const writeText=vi.fn().mockResolvedValue(undefined);
    vi.stubGlobal('navigator',{clipboard:{writeText}});
    render(<IssuedCodesDialog items={[{number:2,code:'00000001',full_name:'Марія'},
      {number:3,code:'00000002',full_name:'Іван'}]} onClose={()=>{}}/>);
    expect(screen.getAllByRole('row')).toHaveLength(3);
    fireEvent.click(screen.getByRole('button',{name:'Копіювати код учня 0003'}));
    await waitFor(()=>expect(writeText).toHaveBeenCalledWith('00000002'));
    fireEvent.click(screen.getByRole('button',{name:'Копіювати всі коди'}));
    await waitFor(()=>expect(writeText).toHaveBeenCalledWith('00000001\n00000002'));
    expect(screen.getByRole('button',{name:'Завантажити CSV'})).toBeEnabled();
  });

  it('explains clipboard failures and supports cancelling with Escape',async()=>{
    vi.stubGlobal('navigator',{clipboard:{writeText:vi.fn().mockRejectedValue(new Error('denied'))}});
    const onClose=vi.fn();
    render(<IssuedCodesDialog items={[{number:4,code:'99999999'}]} onClose={onClose}/>);
    fireEvent.click(screen.getByRole('button',{name:'Копіювати код'}));
    expect(await screen.findByRole('status')).toHaveTextContent('Не вдалося скопіювати');
    fireEvent(screen.getByRole('dialog'),new Event('cancel',{bubbles:true,cancelable:true}));
    expect(onClose).toHaveBeenCalledOnce();
  });
});
