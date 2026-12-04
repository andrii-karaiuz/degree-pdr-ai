import { Check } from 'lucide-react';

export function AdminPhraseField({ expected, value, onChange, disabled, label = 'Перевірочна фраза' }: {
  expected: string;
  value: string;
  onChange: (value: string) => void;
  disabled?: boolean;
  label?: string;
}) {
  const matches = value !== '' && value === expected;

  return <div className="admin-fields admin-phrase-field">
    <label>{label}
      <span className="admin-phrase-control">
        <input value={value} placeholder={expected} onChange={event => onChange(event.target.value)}
          autoComplete="off" autoCapitalize="none" spellCheck={false} maxLength={80} required disabled={disabled} />
        {expected.length > 22 && <span className="admin-phrase-long-hint" aria-hidden="true">{expected}</span>}
        {matches && <Check className="admin-phrase-check" size={17} strokeWidth={2.2} aria-hidden="true" />}
      </span>
    </label>
    <span className="sr-only" aria-live="polite">{matches ? 'Перевірочна фраза збігається' : ''}</span>
  </div>;
}
