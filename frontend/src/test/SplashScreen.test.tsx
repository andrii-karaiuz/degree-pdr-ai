import { StrictMode } from 'react';
import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { SplashScreen, SPLASH_SEEN_KEY, useSplashScreen } from '../components/SplashScreen';
import { TestFormats } from '../components/TestFormats';

function Harness() { const visible = useSplashScreen(); return <><div data-testid="application" inert={visible}>Application already mounted</div>{visible && <SplashScreen />}</>; }
beforeEach(() => { sessionStorage.clear(); vi.useFakeTimers(); vi.stubGlobal('matchMedia', vi.fn(() => ({ matches: false, addEventListener: vi.fn(), removeEventListener: vi.fn() }))); });
afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); });

describe('first visit splash', () => {
  it('mounts the app immediately and releases it after 2.7 seconds under StrictMode', () => {
    render(<StrictMode><Harness /></StrictMode>);
    expect(screen.getByTestId('application')).toHaveAttribute('inert');
    expect(screen.getByRole('img')).toHaveAttribute('src', '/brand/steering-wheel.svg');
    expect(screen.getByText('by karaiuz')).toBeInTheDocument();
    act(() => vi.advanceTimersByTime(2699)); expect(screen.getByRole('status')).toBeInTheDocument();
    act(() => vi.advanceTimersByTime(1)); expect(screen.queryByRole('status')).not.toBeInTheDocument();
    expect(screen.getByTestId('application')).not.toHaveAttribute('inert');
  });
  it('does not show again during the same tab session', () => {
    sessionStorage.setItem(SPLASH_SEEN_KEY, '1'); render(<Harness />); expect(screen.queryByRole('status')).not.toBeInTheDocument();
  });
  it('dismisses promptly when reduced motion is preferred', () => {
    vi.mocked(matchMedia).mockReturnValue({ matches: true, addEventListener: vi.fn(), removeEventListener: vi.fn() } as unknown as MediaQueryList);
    render(<Harness />); act(() => vi.advanceTimersByTime(350)); expect(screen.queryByRole('status')).not.toBeInTheDocument();
  });
  it('continues when browser storage is unavailable', () => {
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => { throw Error('Disabled'); });
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw Error('Disabled'); });
    render(<Harness />); act(() => vi.advanceTimersByTime(2700)); expect(screen.queryByRole('status')).not.toBeInTheDocument();
  });
});

it('opens and closes a placeholder for an unavailable format', () => {
  render(<TestFormats topics={[]} onTopics={vi.fn()} />);
  fireEvent.click(screen.getByRole('button', { name: 'Випадкові питання — у розробці' }));
  expect(screen.getByRole('dialog')).toHaveTextContent('Цей формат ще готується');
  fireEvent.click(screen.getByRole('button', { name: 'Зрозуміло' })); expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
});
