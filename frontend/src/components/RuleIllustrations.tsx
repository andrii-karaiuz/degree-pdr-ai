import { useEffect, useRef, useState } from 'react';
import type { PointerEvent } from 'react';
import { ExternalLink, Maximize, Minus, Plus, X } from 'lucide-react';
import type { RuleIllustration } from '../theory';

const safeSource=(url:string|null|undefined)=>{
  try {const u=new URL(url||'');return u.protocol==='https:'&&!u.username&&!u.password&&(!u.port||u.port==='443');}catch{return false;}
};
export type IllustrationContext = {runId:string;questionId:number}|{kind:'question'};
const localImage=(i:RuleIllustration,context?:IllustrationContext)=>i.status==='approved'&&i.url===(context?('kind' in context?`/api/images/${i.id}`:`/api/runs/${context.runId}/questions/${context.questionId}/explanation/illustrations/${i.id}`):`/api/theory/illustrations/${i.id}`);

function Attribution({item}:{item:RuleIllustration}){
  return <><small>{item.copyright_holder}</small>
    {safeSource(item.source_url)&&<a href={item.source_url} target="_blank" rel="noopener noreferrer">Оригінал <ExternalLink size={12}/></a>}
    {safeSource(item.permission_url)&&<a href={item.permission_url!} target="_blank" rel="noopener noreferrer">Умови використання</a>}
  </>;
}

export function RuleIllustrations({items=[],context,hiddenCaptionIds,reserveSpace=false,compact=false,imageSource}:{items?:RuleIllustration[];context?:IllustrationContext;hiddenCaptionIds?:ReadonlySet<number>;reserveSpace?:boolean;compact?:boolean;imageSource?:(url:string)=>string|undefined}){
  const [opened,setOpened]=useState<RuleIllustration|null>(null);const [zoom,setZoom]=useState(1);
  const dimensions=useRef(new Map<number,{width:number;height:number}>());
  const [failed,setFailed]=useState<number[]>([]);const dialog=useRef<HTMLDialogElement>(null);
  const viewport=useRef<HTMLDivElement>(null);
  const [viewportSize,setViewportSize]=useState({width:0,height:0});
  const pointers=useRef(new Map<number,{x:number;y:number}>());
  const pinch=useRef<{distance:number;zoom:number}|null>(null);
  const currentZoom=useRef(zoom);currentZoom.current=zoom;
  const limitZoom=(value:number)=>Math.max(1,Math.min(4,Math.round(value*100)/100));
  useEffect(()=>{
    if(!opened){dialog.current?.close();return;}
    const trigger=window.document.activeElement as HTMLElement|null;
    const readingPosition={left:window.scrollX,top:window.scrollY,href:window.location.href};
    const previous=window.document.body.style.overflow;
    window.document.body.style.overflow='hidden';dialog.current?.showModal();
    const frame=viewport.current;
    if(frame){frame.scrollLeft=0;frame.scrollTop=0;}
    const resize=new ResizeObserver(entries=>{const box=entries[0].contentRect;setViewportSize({width:box.width,height:box.height});});
    if(frame)resize.observe(frame);
    const wheel=(event:WheelEvent)=>{event.preventDefault();setZoom(z=>limitZoom(z+(event.deltaY<0?.25:-.25)));};
    frame?.addEventListener('wheel',wheel,{passive:false});
    return()=>{resize.disconnect();frame?.removeEventListener('wheel',wheel);window.document.body.style.overflow=previous;
      pointers.current.clear();pinch.current=null;trigger?.focus({preventScroll:true});
      if(window.location.href===readingPosition.href)window.scrollTo({left:readingPosition.left,top:readingPosition.top,behavior:'instant'});};
  },[opened]);
  useEffect(()=>{if(zoom===1&&viewport.current){viewport.current.scrollLeft=0;viewport.current.scrollTop=0;}},[zoom]);
  const approved=items.filter(i=>localImage(i,context)&&!failed.includes(i.id)&&(!imageSource||imageSource(i.url!)));
  const external=imageSource?[]:items.filter(i=>(!localImage(i,context)||failed.includes(i.id))&&safeSource(i.source_url));
  const ratio=opened?.width&&opened?.height?opened.width/opened.height:1;
  const imageWidth=Math.min(viewportSize.width,viewportSize.height*ratio,opened?.width||viewportSize.width)*zoom;
  const imageHeight=imageWidth/ratio;
  if(!items.length)return null;
  function close(){setOpened(null);setZoom(1);}
  function imageLoaded(id:number,img:HTMLImageElement){
    if(!img.naturalWidth||!img.naturalHeight)return;
    const size={width:img.naturalWidth,height:img.naturalHeight};dimensions.current.set(id,size);
    setOpened(current=>current?.id===id&&(current.width!==size.width||current.height!==size.height)?{...current,...size}:current);
  }
  function pointerDown(event:PointerEvent<HTMLDivElement>){
    if(event.button!==0)return;
    event.currentTarget.setPointerCapture(event.pointerId);
    pointers.current.set(event.pointerId,{x:event.clientX,y:event.clientY});
    if(pointers.current.size===2){const [a,b]=[...pointers.current.values()];pinch.current={distance:Math.hypot(a.x-b.x,a.y-b.y),zoom:currentZoom.current};}
  }
  function pointerMove(event:PointerEvent<HTMLDivElement>){
    const old=pointers.current.get(event.pointerId);if(!old)return;
    pointers.current.set(event.pointerId,{x:event.clientX,y:event.clientY});
    if(pointers.current.size===2&&pinch.current){
      const [a,b]=[...pointers.current.values()];
      if(pinch.current.distance>0)setZoom(limitZoom(pinch.current.zoom*Math.hypot(a.x-b.x,a.y-b.y)/pinch.current.distance));
    }else if(pointers.current.size===1){event.currentTarget.scrollLeft+=old.x-event.clientX;event.currentTarget.scrollTop+=old.y-event.clientY;}
  }
  function pointerEnd(event:PointerEvent<HTMLDivElement>){pointers.current.delete(event.pointerId);pinch.current=null;}
  return <div className={`rule-illustrations${compact?' rule-illustrations-compact':''}`}>
    {approved.map(i=><figure key={i.id} className="rule-illustration" data-illustration-id={i.id}>
      <button className="rule-illustration-open" aria-label={`Збільшити: ${i.title}`} onClick={()=>{setZoom(1);setOpened({...i,...dimensions.current.get(i.id)});}}>
        <img loading="lazy" decoding="async" src={imageSource?imageSource(i.url!):i.url!} alt={i.title} width={i.width} height={i.height}
          style={reserveSpace&&i.width&&i.height?{width:Math.min(i.width,480*i.width/i.height),aspectRatio:i.width+' / '+i.height}:undefined}
          onLoad={event=>imageLoaded(i.id,event.currentTarget)} onError={()=>setFailed(v=>v.includes(i.id)?v:[...v,i.id])}/>
        <span aria-hidden={compact||undefined}><Maximize size={16}/>{!compact&&' Збільшити'}</span>
      </button>
      {!compact&&<figcaption>{!hiddenCaptionIds?.has(i.id)&&<strong>{i.title}</strong>}<Attribution item={i}/></figcaption>}
    </figure>)}
    {!!external.length&&<details className="rule-illustration-sources"><summary>Ілюстрації в джерелах · {external.length}</summary>
      <p>{external.some(i=>i.status==='needs_permission')?'Для локального показу цих матеріалів потрібен дозвіл правовласника.':'Локальні копії цих ілюстрацій поки недоступні.'}</p>
      <ul>{external.map((i,index)=><li key={i.id}><span>{i.title}{external.filter(x=>x.title===i.title).length>1?` · ${index+1}`:''}</span>
        <a href={i.source_url} target="_blank" rel="noopener noreferrer" aria-label={`Переглянути ілюстрацію в джерелі: ${i.title} · ${i.id}`}>Переглянути ілюстрацію в джерелі <ExternalLink size={14}/></a>
      </li>)}</ul>
    </details>}
    <dialog ref={dialog} className="illustration-dialog" aria-label={opened?.title||'Ілюстрація'} onCancel={e=>{e.preventDefault();close();}}
      onKeyDown={e=>{if(e.key==='+'||e.key==='='){e.preventDefault();setZoom(z=>limitZoom(z+.5));}else if(e.key==='-'){e.preventDefault();setZoom(z=>limitZoom(z-.5));}else if(e.key==='0'){e.preventDefault();setZoom(1);}}}>
      {opened&&<><div className="illustration-toolbar"><strong>{opened.title}</strong><div>
        <button aria-label="Зменшити ілюстрацію" disabled={zoom<=1} onClick={()=>setZoom(z=>Math.max(1,z-.5))}><Minus size={20}/></button>
        <button aria-label="Скинути масштаб" onClick={()=>setZoom(1)}>{Math.round(zoom*100)}%</button>
        <button aria-label="Збільшити ілюстрацію" disabled={zoom>=4} onClick={()=>setZoom(z=>Math.min(4,z+.5))}><Plus size={20}/></button>
        <button aria-label="Закрити ілюстрацію" autoFocus onClick={close}><X size={22}/></button>
      </div></div><p className="illustration-help">Масштаб: + / −, коліщатко або два пальці. Перетягніть, щоб роздивитися деталі.</p>
      <div ref={viewport} className="illustration-viewport" onPointerDown={pointerDown} onPointerMove={pointerMove} onPointerUp={pointerEnd} onPointerCancel={pointerEnd} onLostPointerCapture={pointerEnd}
        onDoubleClick={()=>setZoom(z=>z>1?1:2)}><div className="illustration-canvas" style={{width:Math.max(viewportSize.width,imageWidth),height:Math.max(viewportSize.height,imageHeight)}}>
        <img src={imageSource?imageSource(opened.url!):opened.url!} alt={opened.title} width={opened.width} height={opened.height} style={{width:imageWidth,height:imageHeight}} draggable={false} onLoad={event=>imageLoaded(opened.id,event.currentTarget)}/>
      </div></div>{compact&&<div className="review-illustration-credit"><Attribution item={opened}/></div>}</>}
    </dialog>
  </div>;
}
