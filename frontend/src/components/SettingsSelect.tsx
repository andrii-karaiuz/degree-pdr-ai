import { ChevronDown } from 'lucide-react';
import type { ComponentPropsWithoutRef } from 'react';

export function SettingsSelect({ label, children, ...props }: ComponentPropsWithoutRef<'select'> & { label: string }) {
  return <label>
    {label}
    <span className="settings-select-control">
      <select {...props}>{children}</select>
      <ChevronDown size={17} strokeWidth={1.75} aria-hidden="true" />
    </span>
  </label>;
}
