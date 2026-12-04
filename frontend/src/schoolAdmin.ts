import type { Device } from './accountApi';

export const studentNumber = (number: number | null) => number === null ? '—' : String(number).padStart(4,'0');
export const adminDate = (value: string | null) => value
  ? new Date(value).toLocaleString('uk-UA',{dateStyle:'short',timeStyle:'short',timeZone:'Europe/Kyiv'}) : '—';
export const purchaseDate = (value: string | null) => value ? value.split('-').reverse().join('.') : '—';
export function localPurchaseDate() {
  const now = new Date();
  return [now.getFullYear(),String(now.getMonth()+1).padStart(2,'0'),String(now.getDate()).padStart(2,'0')].join('-');
}

export const studentStatuses = {
  free:'Вільний', pending: 'Очікує активації', active: 'Активний', revoked: 'Відкликаний',
  expired: 'Прострочений', unregistered: 'Без запису учня',
};
export const codeStatuses = {free:'Вільний',pending:'Очікує активації',active:'Активований', available:'Вільний',activated:'Активований',revoked:'Відкликаний',expired:'Відкликаний'};

export type TrustedDevice = Device & { trusted_since: string | null };
export interface Student {
  number: number | null; account_id: string | null; full_name: string; email: string | null;
  purchased_on: string | null; created_at: string | null; activated_at: string | null;
  status: keyof typeof studentStatuses; device_count: number;
  archived_at: string | null;
}
export type StudentDetail = Student & { devices: TrustedDevice[]; created_by_email: string | null;user_full_name?:string|null };
export interface ThreeDeviceAccount {
  number: number | null; account_id: string; full_name: string | null; email: string | null;
  connected_at: string | null; last_seen_at: string | null; device_count: number;
}
export interface SchoolCode {
  id: string; number: number; full_name: string; email: string | null; purchased_on: string | null;
  recoverable:boolean; issued_at: string; redeemed_at: string | null; status: keyof typeof codeStatuses;
}
export interface JournalEntry {
  id: number; action: string; created_at: string; reason: string | null;
  target_id?:string|null;
  affected_accounts: number | null; affected_devices: number | null; number: number | null; actor: string | null;
  details?: {before?:{full_name?:string;purchased_on?:string|null};after?:{full_name?:string;purchased_on?:string|null};
    order_id?:string;account_id?:string;amount?:number;currency?:string;mode?:string;device_ids?:string[];session_ids?:string[]};
}
export interface AdminList<T> { items: T[]; has_more: boolean }
export interface IssuedCode { number: number; code: string; full_name?: string }
