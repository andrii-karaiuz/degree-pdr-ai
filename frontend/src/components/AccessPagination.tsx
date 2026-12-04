import { ChevronLeft,ChevronRight } from 'lucide-react';

export function AccessPagination({offset,count,total,pageSize,pages,hasMore,loading,onPage,onSize}:{
  offset:number;count:number;total:number;pageSize:number;pages:number;hasMore:boolean;loading:boolean;
  onPage:(offset:number)=>void;onSize:(size:number)=>void;
}){
  return <div className="admin-access-pagination" aria-label="Сторінки доступів">
    <span className="admin-page-range">Показано {total?offset+1:0}–{Math.min(offset+count,total)} із {total}</span>
    <div className="admin-pagination-controls">
      <label>Записів на сторінці<select aria-label="Записів на сторінці" value={pageSize} onChange={e=>onSize(Number(e.target.value))}>
        {[10,25,50,100].map(size=><option key={size} value={size}>{size}</option>)}
      </select></label>
      <div className="admin-pagination-stepper">
        <button type="button" className="button secondary" aria-label="Назад" title="Попередня сторінка" disabled={!offset||loading} onClick={()=>onPage(Math.max(0,offset-pageSize))}><ChevronLeft size={18} aria-hidden="true"/></button>
        <span className="admin-page-position" aria-live="polite">Сторінка {Math.floor(offset/pageSize)+1} із {pages}</span>
        <button type="button" className="button secondary" aria-label="Далі" title="Наступна сторінка" disabled={!hasMore||loading} onClick={()=>onPage(offset+pageSize)}><ChevronRight size={18} aria-hidden="true"/></button>
      </div>
    </div>
  </div>;
}
