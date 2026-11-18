import { ArrowLeft } from 'lucide-react';
import type { ComponentProps } from 'react';
import { TestSettings } from './TestSettings';
import { Loading, Notice } from './Shared';

export function RandomSettings({ loading, loadError, onRetry, ...settings }: Omit<ComponentProps<typeof TestSettings>, 'variant'> & { loading: boolean; loadError: string; onRetry: () => void }) {
  if (loading || loadError) return <section className="test-settings-screen" data-screen="random-settings">
    <button className="back-link" onClick={settings.onBack}><ArrowLeft size={16} /> Назад</button>
    <h1>Випадкові питання</h1>
    {loading ? <Loading text="Завантажуємо доступні запитання…" /> : <Notice retry={onRetry}>{loadError}</Notice>}
  </section>;
  return <TestSettings {...settings} variant="random" />;
}
