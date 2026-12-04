import { fireEvent, render, screen, within } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { Layout } from '../components/Layout';

it('uses the provided logo and one accessible home button without replacing the page heading', () => {
  const onHome = vi.fn(), onTab = vi.fn(), onAccount = vi.fn();
  render(<Layout tab="Тести" title="ТЕМИ" onTab={onTab} onHome={onHome} onAccount={onAccount}><h1>Теми</h1></Layout>);
  const brand = within(screen.getByRole('banner')).getByRole('button', { name: 'На головний екран «Тести»' });
  const logo = within(brand).getByRole('img', { name: 'Логотип Корпорації Автошкіл' });
  expect(logo).toHaveAttribute('src', '/brand/steering-wheel.svg'); expect(logo).toHaveAttribute('width', '48'); expect(logo).toHaveAttribute('height', '48');
  expect(within(brand).getByText('Тести ПДР України')).toBeInTheDocument();
  expect(within(brand).getByText('Корпорація Автошкіл')).toBeInTheDocument();
  expect(within(screen.getByRole('banner')).getByText('by karaiuz')).toBeInTheDocument();
  fireEvent.click(logo); expect(onHome).toHaveBeenCalledTimes(1);
  fireEvent.click(within(screen.getByRole('banner')).getByRole('button', { name: 'Увійти' })); expect(onAccount).toHaveBeenCalledTimes(1);
  expect(screen.getByRole('main', { name: 'ТЕМИ' })).toContainElement(screen.getByRole('heading', { name: 'Теми' }));
  const navigation = screen.getByRole('navigation', { name: 'Головна навігація' });
  expect(within(navigation).getAllByRole('button')).toHaveLength(4);
  fireEvent.click(within(navigation).getByRole('button', { name: 'Теорія' })); expect(onTab).toHaveBeenCalledWith('Теорія');
});
