import {ArrowLeft} from 'lucide-react';

export function BackLink({onBack,disabled}:{onBack:()=>void;disabled?:boolean}){
  return <button type="button" className="back-link" onClick={onBack} disabled={disabled}>
    <ArrowLeft size={16} aria-hidden="true"/> Назад
  </button>;
}
