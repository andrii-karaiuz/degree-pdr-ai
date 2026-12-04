export type EntryMode = 'welcome'|'password'|'register'|'recover'|'login'|'key';

export function entryMode(): EntryMode {
  const url = new URL(location.href);
  const google = new URLSearchParams(url.hash.split('?')[1]).get('google');
  if (url.hash.startsWith('#parameters?') && google) return google==='register'?'register':'password';
  const value = url.searchParams.get('auth');
  return value==='password'||value==='register'||value==='recover'||value==='login'||value==='key' ? value : 'welcome';
}

export function entryUrl(mode: EntryMode) {
  const url = new URL(location.href);
  if (mode==='welcome') url.searchParams.delete('auth');
  else url.searchParams.set('auth',mode);
  return url;
}

export function navigateEntry(mode: EntryMode) {
  history.pushState(null,'',entryUrl(mode));
  window.dispatchEvent(new PopStateEvent('popstate'));
}

const returnKey = 'pdr:google-login-return';
export function rememberGoogleDestination() {
  try { sessionStorage.setItem(returnKey,entryUrl('welcome').href); } catch { /* Storage may be unavailable. */ }
}
export function restoreGoogleDestination() {
  try {
    const saved=sessionStorage.getItem(returnKey);
    sessionStorage.removeItem(returnKey);
    if(saved && location.hash.startsWith('#parameters')){
      const url=new URL(saved);
      if(url.origin===location.origin && url.pathname===location.pathname)history.replaceState(null,'',url);
    }
  } catch { /* Fall back to the server's local callback destination. */ }
}
