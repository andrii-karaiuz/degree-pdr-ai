import { AlertCircle, Bookmark, Check, CheckCircle2, LoaderCircle, Maximize, RotateCcw, X } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { safeImageUrl } from '../api';
import type { AnswerResult, Question } from '../types';

function QuestionImageDialog({src,alt,close}:{src:string;alt:string;close:()=>void}){
  const dialog=useRef<HTMLDialogElement>(null);
  useEffect(()=>{
    const node=dialog.current;
    node?.showModal();
    return()=>node?.close();
  },[]);
  return <dialog ref={dialog} aria-label={alt} className="question-image-dialog" onCancel={event=>{event.preventDefault();close();}}>
    <div><strong>{alt}</strong><button className="icon-button" type="button" onClick={close} aria-label="Закрити зображення"><X size={22}/></button></div>
    <img src={src} alt={alt}/>
  </dialog>;
}

export function QuestionCard({ question, result, pending, onAnswer, onBookmark, bookmarkPending = false, titleId = 'question-title', onReady,onZoom,onOptionPoint,readOnly=false,correctOrdinal,assessmentSelected,answerLocked=false,imageSource }: { question: Question; result?: AnswerResult; pending: number | null; onAnswer?: (ordinal: number,clickCount:number) => void; onBookmark?: () => void; bookmarkPending?: boolean; titleId?: string; onReady?:(id:number,ready:boolean)=>void;onZoom?:(open:boolean,mediaId?:number)=>void;onOptionPoint?:(ordinal:number|null)=>void;readOnly?:boolean;correctOrdinal?:number|null;assessmentSelected?:number;answerLocked?:boolean;imageSource?:(url:string)=>string|undefined }) {
  const [imageStates, setImageStates] = useState<Record<number, 'ready' | 'error'>>({}); const [attempt, setAttempt] = useState(0);
  const [enlarged,setEnlarged]=useState<{src:string;alt:string}|null>(null);
  const imagesReady = question.images.every(i => imageStates[i.id] === 'ready');
  const Option=readOnly?'div':'button';
  useEffect(()=>{onReady?.(question.id,imagesReady);},[onReady,question.id,imagesReady]);
  function retryImages() { setImageStates({}); setAttempt(n => n + 1); }
  return <article className="question-card"><div className="question-toolbar">
    <span className="question-number">№ {question.source_key}</span>
    {onBookmark && <button className={`bookmark-button${question.bookmarked ? ' saved' : ''}`} aria-label={question.bookmarked ? 'Прибрати зі збережених' : 'Зберегти запитання'} aria-pressed={!!question.bookmarked} disabled={bookmarkPending} onClick={onBookmark}><Bookmark size={21} fill={question.bookmarked ? 'currentColor' : 'none'} /></button>}</div><h2 id={titleId} tabIndex={-1}>{question.body}</h2>
    {!!question.images.length && <div className="question-images">{question.images.map(image => {
      const src=imageSource?imageSource(image.url):safeImageUrl(image.url)+(attempt?`?retry=${attempt}`:'');
      const alt=`Ілюстрація ${image.ordinal} до запитання ${question.source_key}`;
      return <figure key={`${image.id}-${attempt}`}>
        {src&&<img src={src} alt={alt} onLoad={() => setImageStates(s => ({ ...s, [image.id]: 'ready' }))} onError={() => setImageStates(s => ({ ...s, [image.id]: 'error' }))} />}
        {src&&imageStates[image.id]==='ready'&&<button className="image-zoom-button" type="button" onClick={()=>{setEnlarged({src,alt});onZoom?.(true,image.id);}} aria-label={`Збільшити ілюстрацію ${image.ordinal}`}><Maximize size={17}/></button>}
        {imageStates[image.id] === 'error' && <div className="image-error" role="alert"><AlertCircle size={20} /><span>Не вдалося завантажити ілюстрацію.</span><button className="text-button" onClick={retryImages}><RotateCcw size={15} /> Спробувати ще раз</button></div>}
      </figure>;
    })}</div>}
    {enlarged&&<QuestionImageDialog {...enlarged} close={()=>{setEnlarged(null);onZoom?.(false);}}/>}
    <div className="answer-caption">{readOnly?'Варіанти відповідей':'Оберіть одну відповідь'}{pending !== null && <span role="status"><LoaderCircle size={15} className="spin" /> Перевіряємо…</span>}{!imagesReady && !Object.values(imageStates).includes('error') && <span role="status">Завантажуємо ілюстрації…</span>}</div>
    <div className="answer-options">{question.options.map(option => {
      const correct = option.ordinal === (result?.correct_ordinal??correctOrdinal);
      const wrong = !!result && option.ordinal === result.selected_ordinal && !result.is_correct;
      const selected = (result?.selected_ordinal??assessmentSelected) === option.ordinal || pending === option.ordinal;
      return <Option key={option.ordinal} className={`answer-option ${correct ? 'correct' : wrong ? 'incorrect' : selected ? 'pending' : ''}`} disabled={readOnly?undefined:!!result || answerLocked || pending !== null || !imagesReady} aria-pressed={readOnly?undefined:selected} onClick={readOnly?undefined:event => onAnswer?.(option.ordinal,event.detail)}
        onPointerEnter={onOptionPoint?event=>{if(event.pointerType==='mouse')onOptionPoint(option.ordinal);}:undefined}
        onPointerLeave={onOptionPoint?event=>{if(event.pointerType==='mouse')onOptionPoint(null);}:undefined}><span className="option-number">{correct ? <Check size={18} /> : wrong ? <X size={18} /> : option.ordinal}</span><span className="option-text">{option.body}{readOnly&&selected&&<small className="review-answer-label">Ваша відповідь</small>}</span>{correct && <span className="answer-state"><Check size={17} /><span className="sr-only">Правильна відповідь</span></span>}{wrong && <span className="answer-state"><X size={17} /><span className="sr-only">Ваша відповідь неправильна</span></span>}</Option>;
    })}</div>
    {result && <div className={`answer-feedback ${result.is_correct ? 'success' : 'failure'}`} role="status">{result.is_correct ? <CheckCircle2 size={22} /> : <AlertCircle size={22} />}<div><strong>{result.is_correct ? 'Правильно! Так тримати.' : 'Цього разу — помилка'}</strong>{!readOnly&&<p>{result.correct_ordinal===undefined?'Правильні варіанти будуть доступні після завершення іспиту.':result.is_correct ? 'Можете переходити до наступного запитання.' : 'Правильну відповідь виділено зеленим. Розберіться з нею та продовжуйте.'}</p>}</div></div>}
    {readOnly&&!result&&assessmentSelected===undefined&&<p className="review-unanswered">Без відповіді</p>}
  </article>;
}
