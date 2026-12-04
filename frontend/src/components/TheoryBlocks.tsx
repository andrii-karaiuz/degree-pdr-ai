import { Bookmark } from 'lucide-react';
import { RuleIllustrations } from './RuleIllustrations';
import { VideoExplanationLinks } from './VideoExplanationLinks';
import { duration, ruleLink } from '../theory';
import type { RuleBlock } from '../theory';
import { ProblemReportButton } from './ProblemReport';
import { ProLock, useProAccess } from './ProInterest';

// One renderer for the reader and lecture accordions: no copied theory text.
export function TheoryBlocks({blocks,sectionNumber,fontSize,bookmarks=[],writing=null,onBookmark,videoId,onSeek,reviewExcerpt=false,reviewBlocks=[],onReview,reportIssues=false,imageSource}:{
  blocks:RuleBlock[];sectionNumber:number;fontSize:number;bookmarks?:{id:number}[];writing?:number|null;
  onBookmark?:(id:number)=>void;videoId?:number;onSeek?:(start:number,end?:number|null)=>void;reviewExcerpt?:boolean;
  reviewBlocks?:number[];onReview?:(id:number)=>void;reportIssues?:boolean;imageSource?:(url:string)=>string|undefined;
}){
  const pro=useProAccess();
  return <div className="theory-blocks" style={{fontSize}}>{blocks.map(b=><article className={`rule-block rule-${b.kind}`} data-block-id={b.id} data-rule-locator={b.locator} key={b.id} id={`rule-${b.locator}`}>
    {!reviewExcerpt&&<div className="rule-actions">{onBookmark&&<button aria-label={`${bookmarks.some(x=>x.id===b.id)?'Прибрати закладку':'Зберегти пункт'} ${b.locator}`} aria-pressed={bookmarks.some(x=>x.id===b.id)} disabled={writing!==null} onClick={()=>onBookmark(b.id)}><Bookmark size={17} fill={bookmarks.some(x=>x.id===b.id)?'currentColor':'none'}/></button>}<a aria-label={`Посилання на пункт ${b.locator}`} href={ruleLink(sectionNumber,b.locator)}>#</a></div>}
    {b.kind==='table'&&b.cells?<div className="rule-table"><table><tbody>{b.cells.map((r,i)=><tr key={i}>{r.map((c,j)=><td key={j} colSpan={c.colspan} rowSpan={c.rowspan}>{c.text}</td>)}</tr>)}</tbody></table></div>:b.kind==='group'?<h2>{b.body}</h2>:b.kind==='editorial'?<details><summary>Примітка про редакцію</summary><p>{b.body}</p></details>:<p>{b.body}</p>}
    <RuleIllustrations items={b.illustrations} reserveSpace={sectionNumber===33&&!!onBookmark} compact={reviewExcerpt} imageSource={imageSource}/>
    {reportIssues&&b.kind!=='group'&&b.kind!=='editorial'&&
      <ProblemReportButton context={{kind:'theory',block_id:b.id}}/>}
    {!reviewExcerpt&&reviewBlocks.includes(b.id)&&(pro.locked?
      <button type="button" className="text-button" aria-haspopup="dialog" onClick={()=>pro.open('ai_review','theory_section')}>Повторити це правило <ProLock size={15}/></button>:
      <a className="text-button" href={`#tests/review/section/${sectionNumber}`}
        onClick={onReview?event=>{if(event.metaKey||event.ctrlKey||event.shiftKey||event.altKey)return;event.preventDefault();onReview(b.id);}:undefined}>Повторити це правило</a>)}
    {!reviewExcerpt&&(videoId&&onSeek?b.video_explanations?.some(v=>v.video_id===videoId)?<div className="theory-segment">{b.video_explanations.filter(v=>v.video_id===videoId).map(v=><button className="text-button" key={v.id} onClick={()=>onSeek(v.start_seconds,v.end_seconds)}>Дивитися з {duration(v.start_seconds)}</button>)}</div>:null:<VideoExplanationLinks items={b.video_explanations} compact/>)}
  </article>)}</div>;
}
