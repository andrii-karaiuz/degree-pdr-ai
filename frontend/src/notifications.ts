import { accountCall } from './accountApi';

export type NoticeCategory = 'learning'|'achievement'|'forum'|'security'|'account'|'admin'|'news'|'materials'|'update'|'promotion';
export type AccountNotice = {
  id:number; category:NoticeCategory; title:string; body:string; href:string|null;
  created_at:string; read_at:string|null; dismissible:boolean;
};
export type NoticePage = {items:AccountNotice[]; unread_count:number; updated_at:string|null; next:number|null};
export type NoticeSettings = {
  reminders:boolean; reminder_time:string; timezone:string;
  forum_replies:boolean; achievements:boolean; news:boolean;
};
export type NoticePreferences = {settings:NoticeSettings};

export function fetchNotices({unread=false,before,limit=25}:{unread?:boolean;before?:number;limit?:number}={}) {
  const query = new URLSearchParams({limit:String(limit)});
  if (unread) query.set('unread','true');
  if (before) query.set('before',String(before));
  return accountCall<NoticePage>('/notifications?'+query);
}

export function noticeLocation(href:string|null) {
  if (!href) return null;
  if (/^#[a-z][a-z0-9/-]*$/i.test(href)) return {href,external:false};
  try {
    const url=new URL(href);
    if (url.protocol==='https:'&&!url.username&&!url.password) return {href:url.href,external:true};
  } catch { /* Unusable links render as ordinary notifications. */ }
  return null;
}
