import {duration,videoLink} from '../theory';
import type {VideoExplanation} from '../theory';

export function VideoExplanationLinks({items,compact=false}:{items?:VideoExplanation[];compact?:boolean}){
 if(!items?.length)return null;
 return <div aria-label="Відеопояснення">{items.map(video=><div className="theory-segment" key={video.id}>
  <a className={compact?'text-button':'button secondary'} href={videoLink(video.video_id,video.start_seconds,video.end_seconds)} target="_blank" rel="noopener noreferrer">Відеопояснення · {duration(video.start_seconds)}</a>
  {!compact&&<p>{video.title||video.lecture_title}<br/><small>{video.lecture_title} · {duration(video.start_seconds)}–{duration(video.end_seconds)}</small>{video.summary&&<><br/>{video.summary}</>}</p>}
 </div>)}</div>;
}
