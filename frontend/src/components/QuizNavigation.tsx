import {ArrowLeft,ArrowRight} from 'lucide-react';
import type {MouseEventHandler,ReactNode} from 'react';

export function QuizTopbar({position,total,onBack,children}:{position:number;total:number;onBack:()=>void;children?:ReactNode}){
  return <div className="quiz-topbar">
    <button type="button" className="back-link" onClick={onBack}><ArrowLeft size={18}/> Назад</button>
    <strong className="quiz-counter" aria-label="Поточне запитання">{position} / {total}</strong>
    <div className="quiz-topbar-action">{children}</div>
  </div>;
}

export function QuizNext({onClick,disabled,label='Далі'}:{onClick:MouseEventHandler<HTMLButtonElement>;disabled?:boolean;label?:string}){
  return <button type="button" className="button primary" disabled={disabled}
    onKeyDown={event=>{if(event.repeat&&(event.key==='Enter'||event.key===' '))event.preventDefault();}}
    onClick={onClick}>{label}<ArrowRight size={18}/></button>;
}
