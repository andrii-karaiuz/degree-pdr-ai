export type ForumStatus = 'draft'|'new'|'waiting'|'answered'|'published'|'hidden'|'rejected';
export type ForumSource = {label:string;url:string};
export type ForumSummary = {id:string;kind:'faq'|'question';title:string;status:ForumStatus;pinned:boolean;updated_at:string};
export type ForumTopic = ForumSummary & {question:string;answer:string;sources:ForumSource[];video_url:string|null;own?:boolean;rejection_reason?:string|null};
export type AdminTopic = ForumTopic & {author_id:string|null;updated_by:string|null;created_at:string;sort_order:number;revision:number};
export type ForumPage<T=ForumSummary> = {items:T[];has_more:boolean};
export const forumStatus:Record<ForumStatus,string> = {
  draft:'Чернетка',new:'Нове',waiting:'Очікує відповіді',answered:'Є відповідь',published:'Опубліковано',hidden:'Приховано',rejected:'Відхилено',
};
