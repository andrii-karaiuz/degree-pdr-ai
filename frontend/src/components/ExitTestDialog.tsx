import { useEffect, useRef } from 'react';

export function ExitTestDialog({ open, unanswered, blocked, finishing = false, error, onExit, onResults, onContinue }: { open: boolean; unanswered: number; blocked: boolean; finishing?: boolean; error: string; onExit: () => void; onResults: () => void; onContinue: () => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => { if (open) ref.current?.showModal(); else ref.current?.close(); }, [open]);
  return <dialog ref={ref} className="confirm-dialog exit-test-dialog" aria-labelledby="exit-test-title" onCancel={event => { event.preventDefault(); onContinue(); }}><h2 id="exit-test-title">Вийти з тесту?</h2><div className="dialog-copy"><p>Відповіді залишаться в історії. Запитань без відповіді: <strong>{unanswered}</strong>. Вони не зараховуються як помилки.</p>{blocked && <p role="status">Дочекайтеся завершення збереження…</p>}{error && <p className="exit-error" role="alert">{error}</p>}</div><div className="exit-dialog-actions"><button className="button secondary" onClick={onExit} disabled={blocked}>Вийти</button><button className="button primary" onClick={onResults} disabled={blocked}>Результати</button><button className="button secondary continue-test" autoFocus disabled={finishing} onClick={onContinue}>Продовжити тест</button></div></dialog>;
}
