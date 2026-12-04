import { useEffect, useRef, useState } from 'react';
import { accountCall } from '../accountApi';
import type { AccountAccess } from '../api';
import { PasswordField } from './AccountPasswordField';

export function AdminConfirmation({ account, onConfirmed, requireAdmin = true }: {
  account: AccountAccess;
  onConfirmed: (account: AccountAccess) => void;
  requireAdmin?: boolean;
}) {
  const [methods, setMethods] = useState({ email: false, phone: false, google: false });
  const [password, setPassword] = useState('');
  const [challenge, setChallenge] = useState('');
  const [code, setCode] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const popup = useRef<Window | null>(null);
  const timer = useRef<number | undefined>(undefined);

  useEffect(() => {
    let active = true;
    void accountCall<typeof methods>('/methods').then(value => {
      if (active) setMethods(value);
    }).catch(() => {});
    return () => {
      active = false;
      clearInterval(timer.current);
      popup.current?.close();
    };
  }, []);

  async function confirmed() {
    const current = await accountCall<AccountAccess>('');
    if (!current.authenticated || (requireAdmin && !current.admin) || !current.recent_confirmation) throw new Error('Особу не підтверджено. Спробуйте ще раз.');
    setPassword('');
    setChallenge('');
    setCode('');
    onConfirmed(current);
  }

  async function run(task: () => Promise<void>) {
    setBusy(true);
    setError('');
    try { await task(); }
    catch (failure) { setError((failure as Error).message); }
    finally { setBusy(false); }
  }

  function confirmGoogle() {
    const windowForGoogle = window.open('about:blank', '_blank', 'popup');
    if (!windowForGoogle) {
      setError('Дозвольте спливне вікно для підтвердження через Google.');
      return;
    }
    windowForGoogle.opener = null;
    popup.current = windowForGoogle;
    void run(async () => {
      try {
        const { url } = await accountCall<{ url: string }>('/google/start', 'POST', { purpose: 'confirm' });
        windowForGoogle.location.assign(url);
        await new Promise<void>((resolve, reject) => {
          const started = Date.now();
          timer.current = window.setInterval(() => {
            if (windowForGoogle.closed || Date.now() - started > 120_000) {
              clearInterval(timer.current);
              reject(new Error('Підтвердження через Google перервано.'));
              return;
            }
            let hash: string;
            try { hash = windowForGoogle.location.hash; }
            catch { return; }
            if (hash.startsWith('#parameters')) {
              clearInterval(timer.current);
              if (hash.includes('google=')) reject(new Error('Не вдалося підтвердити особу через Google.'));
              else resolve();
            }
          }, 300);
        });
        await confirmed();
      } finally {
        windowForGoogle.close();
      }
    });
  }

  return <section className="admin-confirmation" aria-label="Підтвердження особи">
    <h3>Підтвердження особи</h3>
    {error && <p role="alert">{error}</p>}
    {challenge ? <form className="admin-fields" onSubmit={event => {
      event.preventDefault();
      void run(async () => {
        await accountCall('/challenge/verify','POST',{ id: challenge, code, password: null });
        await confirmed();
      });
    }}>
      <label>Код підтвердження<input value={code} onChange={e => setCode(e.target.value)} autoComplete="one-time-code"
        inputMode="numeric" pattern="[0-9]{8}" maxLength={8} required /></label>
      <button className="button secondary" disabled={busy || !/^[0-9]{8}$/.test(code)}>Підтвердити код</button>
      <button type="button" className="text-button" onClick={() => { setChallenge(''); setCode(''); }}>Інший спосіб</button>
    </form> : <>
      {account.has_password && <form className="admin-fields" onSubmit={event => {
        event.preventDefault();
        void run(async () => {
          await accountCall('/confirm/password', 'POST', { password });
          await confirmed();
        });
      }}>
        <PasswordField label="Поточний пароль" value={password} onChange={setPassword} autoComplete="current-password" />
        <button className="button secondary" disabled={busy}>Підтвердити особу</button>
      </form>}
      <div className="admin-actions">
        {(account.providers || []).map(provider => {
          if (provider === 'google' && methods.google) return <button key={provider} className="text-button"
            disabled={busy} onClick={confirmGoogle}>Підтвердити через Google</button>;
          if ((provider !== 'email' && provider !== 'phone') || !methods[provider]) return null;
          return <button key={provider} className="text-button" disabled={busy} onClick={() => void run(async () => {
            const result = await accountCall<{ id: string }>('/challenge', 'POST', { channel: provider, purpose: 'confirm' });
            setChallenge(result.id);
          })}>{provider === 'email' ? 'Код на email' : 'Код через SMS'}</button>;
        })}
      </div>
    </>}
  </section>;
}
