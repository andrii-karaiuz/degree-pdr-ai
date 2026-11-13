import { AlertCircle, ArrowRight, LoaderCircle } from 'lucide-react';
import { useEffect, useRef } from 'react';
import type { ReactNode } from 'react';

export function Notice({ children, retry }: { children: ReactNode; retry?: () => void }) {
  return <div className="error-notice" role="alert"><AlertCircle size={20} /><div>{children}{retry && <button className="text-button" onClick={retry}>Спробувати ще раз <ArrowRight size={15} /></button>}</div></div>;
}
export function Loading({ text = 'Завантажуємо…' }: { text?: string }) { return <div className="loading" role="status"><LoaderCircle className="spin" size={24} /><span>{text}</span></div>; }
export function ConfirmDialog({ open, title, children, confirm, onConfirm, onClose }: { open: boolean; title: string; children: ReactNode; confirm: string; onConfirm: () => void; onClose: () => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => { if (open) ref.current?.showModal(); else ref.current?.close(); }, [open]);
  return <dialog ref={ref} className="confirm-dialog" aria-labelledby="dialog-title" onCancel={e => { e.preventDefault(); onClose(); }}><h2 id="dialog-title">{title}</h2><div className="dialog-copy">{children}</div><div className="dialog-actions"><button className="button secondary" autoFocus onClick={onClose}>Продовжити тест</button><button className="button primary" onClick={onConfirm}>{confirm}</button></div></dialog>;
}
