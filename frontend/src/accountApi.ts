import { personal, resetAnonymousSession } from './api';
import { entryUrl } from './authLocation';
import { CONSENT_CHANGED, discardLearningBuffer } from './learningInteractionBuffer';
import { persistAndroidSession } from './offline/storage';

export interface Device {
  id: string;
  label: string;
  last_seen_at: string;
  signed_in: boolean;
  slot: number;
}
export const accountCall = <T,>(path: string, method = 'GET', body?: object) =>
  personal<T>('/api/account' + path, {method, body: body && JSON.stringify(body)});

export async function signOut(){
  await accountCall('/logout','POST');
  await persistAndroidSession();
  window.dispatchEvent(new CustomEvent(CONSENT_CHANGED,{detail:'revoked'}));
  discardLearningBuffer();
  resetAnonymousSession();
  const destination=entryUrl('welcome');
  destination.hash='';
  history.replaceState(null,'',destination);
  location.reload();
}
