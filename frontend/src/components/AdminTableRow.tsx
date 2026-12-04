import type { ComponentPropsWithoutRef } from 'react';

type Props = ComponentPropsWithoutRef<'tr'> & { onOpen?: () => void };
const separateAction = 'a,button,input,select,textarea,label,summary,[role="button"],[role="link"],[contenteditable="true"],[data-row-action]';

export function AdminTableRow({ onOpen, children, ...props }: Props) {
  return <tr {...props} tabIndex={onOpen ? 0 : undefined}
    onClick={event => {
      if (event.defaultPrevented || (event.target instanceof Element && event.target.closest(separateAction))) return;
      onOpen?.();
    }}
    onKeyDown={event => {
      if (!onOpen || event.defaultPrevented || event.target !== event.currentTarget) return;
      if (event.key === 'Enter' || event.key === ' ') {
        event.preventDefault();
        if (!event.repeat) onOpen();
      }
    }}>{children}</tr>;
}
