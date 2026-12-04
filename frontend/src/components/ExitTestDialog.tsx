import { useEffect, useRef } from 'react';

export function ExitTestDialog({ open, unanswered, blocked, finishing = false, error, review, onExit, onResults, onContinue, pause=false }: { open: boolean; unanswered: number; blocked: boolean; finishing?: boolean; error: string; review?:'personal'|'demo'; onExit: () => void; onResults: () => void; onContinue: () => void;pause?:boolean|'server' }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => { if (open) ref.current?.showModal(); else ref.current?.close(); }, [open]);
  const unfinished=!!review&&unanswered>0;
  return <dialog ref={ref} className="confirm-dialog exit-test-dialog" aria-labelledby="exit-test-title" onCancel={event => { event.preventDefault(); onContinue(); }}>
    <h2 id="exit-test-title">{unfinished?'Повторення не завершено':'Вийти з тесту?'}</h2>
    <div className="dialog-copy">
      {pause==='server'?<p>Відповіді збережено. Ви зможете продовжити з тієї самої добірки пізніше.</p>:pause?<p>Відповіді збережено на телефоні. Ви зможете продовжити цю добірку пізніше.</p>:unfinished?<p>Запитань без відповіді: <strong>{unanswered}</strong>. {review==='personal'&&'Ви зможете продовжити з тієї самої добірки.'}</p>:
        <p>Відповіді залишаться в історії. Запитань без відповіді: <strong>{unanswered}</strong>. Вони не зараховуються як помилки.</p>}
      {blocked && <p role="status">Дочекайтеся завершення збереження…</p>}{error && <p className="exit-error" role="alert">{error}</p>}
    </div>
    <div className={`exit-dialog-actions${unfinished?' review-exit-actions':''}`}>
      <button className="button secondary" onClick={onExit} disabled={blocked}>{pause?'Продовжити пізніше':unfinished&&review==='personal'?'Зберегти і вийти':'Вийти'}</button>
      {!unfinished&&!pause&&<button className="button primary" onClick={onResults} disabled={blocked}>Результати</button>}
      <button className={`button ${unfinished?'primary':'secondary'} continue-test`} autoFocus disabled={finishing} onClick={onContinue}>Продовжити тест</button>
    </div>
  </dialog>;
}
