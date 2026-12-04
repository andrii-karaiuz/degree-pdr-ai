import { UserRound } from 'lucide-react';

export function ProgressAvatar({ login, firstName, lastName, progress, authenticated, large = false }: {
  login?: string | null; firstName?:string;lastName?:string; progress?: number; authenticated: boolean; large?: boolean;
}) {
  const initial = ([firstName,lastName].map(name=>name?.trim().charAt(0)||'').join('') ||
    (login?.includes('@')?login.trim().charAt(0):''))?.toLocaleUpperCase('uk-UA');
  return <span className={`progress-avatar${large ? ' progress-avatar-large' : ''}${authenticated ? '' : ' progress-avatar-guest'}`}
    aria-hidden="true">
    {authenticated && progress !== undefined && <svg className="progress-avatar-ring" viewBox="0 0 100 100">
      <circle className="progress-avatar-track" cx="50" cy="50" r="46" />
      <circle className="progress-avatar-value" cx="50" cy="50" r="46" pathLength="100"
        strokeDasharray={`${Math.max(0,Math.min(100,progress))} 100`} transform="rotate(-90 50 50)" />
    </svg>}
    <span className="progress-avatar-center">{authenticated && initial ? initial : <UserRound size={large ? 34 : 20} />}</span>
  </span>;
}
