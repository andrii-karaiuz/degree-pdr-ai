import {useEffect,useState} from 'react';
import {personal} from '../api';
import type {ApiError} from '../api';
import {Loading,Notice} from './Shared';
import {RuleIllustrations} from './RuleIllustrations';
import {VideoExplanationLinks} from './VideoExplanationLinks';
import {normativeNumber,ruleLink} from '../theory';
import {TheoryBlocks} from './TheoryBlocks';
import {SchoolAccessNotice} from './SchoolAccessNotice';
import type {NormativeContext,RuleIllustration,VideoExplanation} from '../theory';
import {groupExplanationRules,redundantIllustrationTitles} from '../explanationGroups';
import type {ExplanationRule} from '../explanationGroups';
import {learnerCopy,sourceMetadata} from '../explanationCopy';
export type OpenRule=(section:number,locator:string)=>void|Promise<void>;
interface Explanation {author_note?:{text:string;source_title:string;source_url:string};videos?:VideoExplanation[];status:'ready'|'pending'|'no_direct_rule';illustrations?:(RuleIllustration&{block_id:number})[];rules:ExplanationRule[];normative_context?:NormativeContext|null;external?:{explanation_type:string;explanation_text:string;source_title:string;source_url:string;source_section:string;source_date:string|null}}
function publicSource(value:string){try{const u=new URL(value);return u.protocol==='https:'&&!u.username&&!u.password?u.href:null;}catch{return null;}}
function referenceHeading(section:number,point:string){
 if(!point)return `Відповідно до розділу ${section} ПДР України`;
 if(section===33)return `Відповідно до розділу 33 ПДР України — дорожній знак ${point}`;
 if(section===34)return `Відповідно до розділу 34 ПДР України — дорожня розмітка ${point}`;
 return `Відповідно до пункту ${point} ПДР України`;
}
export function LearnerText({text}:{text:string}){return <>{text.split(/\n\s*\n/).filter(p=>p.trim()).map((paragraph,i)=><p key={i}>{paragraph}</p>)}</>;}
export function ExplanationPanel({runId,questionId,onOpenRule}:{runId:string;questionId:number;onOpenRule?:OpenRule}){
 const [data,setData]=useState<Explanation|null>(null);const [error,setError]=useState<ApiError|null>(null);const [retry,setRetry]=useState(0);
 useEffect(()=>{const c=new AbortController();setData(null);setError(null);void personal<Explanation>(`/api/runs/${runId}/questions/${questionId}/explanation`,{signal:c.signal}).then(v=>{if(!c.signal.aborted)setData(v);}).catch(e=>{if(!c.signal.aborted)setError(e);});return()=>c.abort();},[runId,questionId,retry]);
 const groups=groupExplanationRules(data?.status==='ready'?data.rules:[]);
 const blockIds=new Set(groups.flatMap(group=>group.rules.map(rule=>rule.block_id)));
 const illustrations=(data?.illustrations||[]).filter(image=>blockIds.has(image.block_id));
 const hiddenCaptionIds=redundantIllustrationTitles(illustrations);
 const metadata=data?.external?sourceMetadata(data.external.source_title,data.external.source_section):null;
 const context=data?.normative_context;
 return <section className="question-explanation" aria-label="Пояснення">
  <h2>Пояснення</h2>
  {error?.schoolAccessRequired?<SchoolAccessNotice/>:error?<Notice retry={()=>setRetry(n=>n+1)}>{error.message}</Notice>:!data?<Loading text="Завантажуємо пояснення…"/>:data.status!=='ready'?<p role="status">Пояснення готується.{data.status==='no_direct_rule'?' Для цього запитання потрібне окреме джерело поза текстом ПДР.':''}</p>:<>
   {data.external&&<article>
    <LearnerText text={learnerCopy(data.external.explanation_text,data.author_note?.text)}/>
    {metadata?.title&&<h3>{metadata.title}</h3>}{metadata?.section&&<p>{metadata.section}</p>}
    {data.external.source_date&&<small>Дата джерела: {data.external.source_date}</small>}
    {publicSource(data.external.source_url)&&<a className="button secondary" href={publicSource(data.external.source_url)!} target="_blank" rel="noopener noreferrer">Переглянути джерело</a>}
   </article>}
   {groups.map(group=><article key={group.key} className="explanation-rule-group" data-rule-point={group.pointCode}>
    <h3>{context?(context.labels[group.anchor.block_id]?.title??'Теоретичний матеріал'):referenceHeading(group.section,group.pointCode)}</h3>
    {context&&context.labels[group.anchor.block_id]?.number&&
      <p className="cabinet-muted">{normativeNumber(context.labels[group.anchor.block_id])}</p>}
    {group.rules.map((rule,index)=><div className="explanation-rule-fragment" key={`${rule.block_id}:${rule.locator}:${index}`} data-rule-block={rule.block_id}>
     {!context?.rules.some(block=>block.id===rule.block_id)&&<blockquote>{rule.body}</blockquote>}
     {rule.application_text&&<LearnerText text={learnerCopy(rule.application_text,data.author_note?.text)}/>}
     <RuleIllustrations items={illustrations.filter(i=>i.block_id===rule.block_id)} context={{runId,questionId}} hiddenCaptionIds={hiddenCaptionIds}/>
    </div>)}
    <footer className="explanation-rule-footer">
     <small>Редакція від {group.editionDate}</small>
     {onOpenRule?<button className="button secondary" onClick={()=>void onOpenRule(group.section,group.anchor.locator)}>Перейти до теорії</button>:<a className="button secondary" href={ruleLink(group.section,group.anchor.locator)}>Перейти до теорії</a>}
    </footer>
   </article>)}
   {context&&<TheoryBlocks blocks={context.rules} sectionNumber={0} fontSize={16} reviewExcerpt/>}
   <VideoExplanationLinks items={data.videos?.filter(video=>video.kind==='lecture')}/>
   {data.author_note?.text.trim()&&<aside className="author-note" aria-label="Примітка автошколи">
    <h3>Примітка автошколи</h3><LearnerText text={data.author_note.text}/>
    {publicSource(data.author_note.source_url)&&<a href={publicSource(data.author_note.source_url)!} target="_blank" rel="noopener noreferrer">{data.author_note.source_title}</a>}
   </aside>}

  </>}
 </section>;
}
