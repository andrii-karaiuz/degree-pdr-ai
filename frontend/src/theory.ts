export interface RuleRevision { id:number; edition_date:string; source_url:string; source_sha256:string; rights_note:string; publication_note:string }
export interface RuleSection { id:number; number:number; title:string; block_count?:number }
export interface RuleIllustration { id:number;point_code:string;title:string;source_url:string;copyright_holder:string;usage_permission:string;permission_url:string|null;status:'approved'|'needs_permission'|'unavailable'|'conflict';url:string|null;width?:number;height?:number }
export interface VideoExplanation {kind:'lecture';id:number;video_id:number;youtube_id:string;lecture_title:string;title:string;summary:string;start_seconds:number;end_seconds:number}
export interface RuleBlock { id:number; locator:string; number:string|null; body:string; kind:string; group_code:string|null; source_anchor:string|null; cells:{text:string;colspan:number;rowspan:number}[][]|null;illustrations?:RuleIllustration[];video_explanations?:VideoExplanation[] }
export interface RuleLabel {title:string|null;number:string|null;is_sign:boolean;is_marking:boolean}
export interface NormativeContext {rules:(RuleBlock&{section_number:number})[];labels:Record<number,RuleLabel>}
export interface RulePresentation {parents:Record<number,number>;labels:Record<number,RuleLabel>;shared:Record<number,number[]>;learning_illustrations?:number[]}
export function normativeNumber(label:RuleLabel){return `${label.is_sign?'Знак':label.is_marking?'Розмітка':'Пункт'} ${label.number} ПДР України`;}
export function localNormativeRules(blocks:RuleBlock[],selected:number[],presentation?:RulePresentation){
  if(!presentation)return blocks.filter(block=>selected.includes(block.id));
  const include=new Set(selected);
  const children=new Map<number,number[]>();
  for(const [child,parent] of Object.entries(presentation.parents)){
    const siblings=children.get(parent)??[];
    siblings.push(Number(child));children.set(parent,siblings);
  }
  const descendants=new Set<number>();
  for(const id of selected){
    let parent=presentation.parents[id];
    while(parent!==undefined&&!include.has(parent)){include.add(parent);parent=presentation.parents[parent];}
    const pending=[...(children.get(id)??[])];
    for(const child of pending){
      if(descendants.has(child))continue;
      descendants.add(child);include.add(child);
      pending.push(...(children.get(child)??[]));
    }
    for(const shared of presentation.shared[id]??[])include.add(shared);
  }
  const artwork=new Set(presentation.learning_illustrations??[]);
  return blocks.filter(block=>include.has(block.id)).map(block=>presentation.learning_illustrations
    ? {...block,illustrations:block.illustrations?.filter(image=>artwork.has(image.id))}:block);
}
export interface LectureMapping { section_number:number; section_title:string; group_code:string; status:string }
export interface LectureTheoryTopic { id:string;section_number:number;title:string;block_ids:number[];group_code:string|null;start_seconds:number|null;basis:string }
export interface Lecture { id:number; youtube_id:string; title:string; description:string; duration_seconds:number|null; thumbnail_url:string; embedding_status:string; mapping_status:string; mappings:LectureMapping[]; watch_url:string; start_seconds?:number;end_seconds?:number|null;chapters?:{id:number;start_seconds:number;end_seconds:number;title:string}[]; theory_topics?:LectureTheoryTopic[]; segments?:{id:number;start_seconds:number;end_seconds?:number|null;title?:string;summary?:string;references:{block_id?:number;locator:string;number:string|null;section_number:number}[]}[] }
export interface ReadingState { bookmarks:{id:number;locator:string;number:string|null;excerpt:string;section_number:number;section_title:string}[];progress:{block_id:number;locator:string;section_number:number}|null;font_size:number }
export interface SectionDocument { revision:RuleRevision;section:RuleSection & {groups:{code:string;title:string}[];blocks:RuleBlock[];videos:Lecture[];presentation?:RulePresentation} }
export interface RuleSearch { items:{id:number;locator:string;number:string|null;excerpt:string;section_number:number;section_title:string}[];total:number;page:number;page_size:number }
export const ruleLink=(section:number,locator:string)=>`#theory/section/${section}/${encodeURIComponent(locator)}`;
export function duration(seconds:number|null){if(seconds===null)return 'Тривалість не отримано';const h=Math.floor(seconds/3600),m=Math.floor(seconds%3600/60),s=seconds%60;return h?`${h}:${String(m).padStart(2,'0')}:${String(s).padStart(2,'0')}`:`${m}:${String(s).padStart(2,'0')}`;}
export const videoLink=(id:number,start:number,end?:number|null)=>`#theory/video/${id}/${start}${end!=null?`/${end}`:''}`;
export function youtubeEmbed(id:string,start=0,end?:number|null){if(!/^[\w-]{11}$/.test(id)||!Number.isInteger(start)||start<0||start>86400||end!=null&&(!Number.isInteger(end)||end<=start||end>86400))throw Error('Некоректне посилання');return `https://www.youtube-nocookie.com/embed/${id}?start=${start}${end!=null?`&end=${end}`:''}&enablejsapi=1&playsinline=1&hl=uk&origin=${encodeURIComponent(location.origin)}`;}
