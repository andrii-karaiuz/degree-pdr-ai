import {useEffect,useState} from 'react';
import {accountCall} from '../accountApi';
import {adminDate} from '../schoolAdmin';
import {proFeatureLabels} from './ProInterest';
import type {ProFeature} from './ProInterest';

type Interest = {
  account_id:string;name:string;email:string|null;features:Partial<Record<ProFeature,number>>;
  clicks:number;distinct_features:number;last_interest:string;last_training:string|null;recent_clicks:number;
  high_interest:boolean;last_offer:string|null;modal_shown:number;buy_clicks:number;dismissed:number;
  after_modal:boolean;after_offer:boolean;
};
type Report = {items:Interest[];has_more:boolean;totals:{modal_audience:number;modal_buyers:number;offer_audience:number;offer_buyers:number}};
const headings=['Користувач','Функції','Натискання','Останній інтерес','Показ пропозиції','Конверсія LiqPay'];
const pageSize=25;

export function AdminProInterest() {
  const [feature,setFeature]=useState('all');
  const [status,setStatus]=useState('all');
  const [offset,setOffset]=useState(0);
  const [report,setReport]=useState<Report>();
  const [error,setError]=useState('');
  const [revision,setRevision]=useState(0);
  useEffect(()=>{
    let current=true;
    setReport(undefined);setError('');
    const query=new URLSearchParams({feature,status,offset:String(offset),limit:String(pageSize)});
    void accountCall<Report>('/admin/pro-interest?'+query).then(result=>{if(current)setReport(result);})
      .catch(failure=>{if(current)setError(failure.message);});
    return ()=>{current=false;};
  },[feature,status,offset,revision]);
  return <section className="admin-card" aria-labelledby="admin-pro-interest-heading">
    <h2 id="admin-pro-interest-heading">Інтерес до PRO</h2>
    <div className="admin-toolbar admin-fields admin-interest-filters">
      <label>Функція<select aria-label="Функція" value={feature} onChange={e=>{setFeature(e.target.value);setOffset(0);}}>
        <option value="all">Усі функції</option>
        {Object.entries(proFeatureLabels).map(([key,label])=><option key={key} value={key}>{label}</option>)}
      </select></label>
      <label>Користувачі<select aria-label="Користувачі" value={status} onChange={e=>{setStatus(e.target.value);setOffset(0);}}>
        <option value="all">Усі з інтересом до PRO</option><option value="high">Високий інтерес</option>
        <option value="offered">Бачили пропозицію</option><option value="converted">Купили після пропозиції</option>
      </select></label>
    </div>
    <p className="admin-empty">Конверсія враховує підтверджену оплату LiqPay упродовж 7 днів після показу.</p>
    {error?<p role="alert">{error} <button type="button" className="text-button" onClick={()=>setRevision(n=>n+1)}>Спробувати ще раз</button></p>:
      !report?<p role="status">Завантажуємо статистику…</p>:!report.items.length?<p className="admin-empty">За цими фільтрами записів немає.</p>:
        <><p>Купили після вікна — {report.totals.modal_buyers} із {report.totals.modal_audience}. Після пропозиції — {report.totals.offer_buyers} із {report.totals.offer_audience}.</p>
        <div className="admin-table-wrap"><table className="admin-table admin-interest-table" role="table">
          <thead role="rowgroup"><tr role="row">{headings.map(label=><th scope="col" key={label}>{label}</th>)}</tr></thead>
          <tbody role="rowgroup">{report.items.map(row=>{
            const cells=[
              <><strong>{row.name||row.email||'Учень'}</strong>{row.name&&row.email&&<small>{row.email}</small>}{row.high_interest&&<small>Високий інтерес</small>}</>,
              <>{(Object.entries(row.features) as [ProFeature,number][]).map(([key,count])=><span key={key}>{proFeatureLabels[key]} — {count}</span>)}<small>Різних функцій — {row.distinct_features}</small></>,
              <>{row.clicks} <small>За 7 днів — {row.recent_clicks}</small><small>Вікно — {row.modal_shown} · «Купити» — {row.buy_clicks} · без дії — {row.dismissed}</small></>,
              <>{adminDate(row.last_interest)}{row.last_training&&<small>Навчання — {adminDate(row.last_training)}</small>}</>,row.last_offer?adminDate(row.last_offer):'—',
              <>Після вікна — {row.after_modal?'так':'ні'}<small>Після пропозиції — {row.after_offer?'так':'ні'}</small></>,
            ];
            return <tr key={row.account_id} role="row">{cells.map((cell,index)=><td key={headings[index]} role="cell" data-label={headings[index]}><span className="admin-mobile-label" aria-hidden="true">{headings[index]}</span><div className="admin-interest-cell">{cell}</div></td>)}</tr>;
          })}</tbody>
        </table></div></>}
    {report&&(offset>0||report.has_more)&&<div className="pro-interest-actions" aria-label="Сторінки статистики">
      <button type="button" className="button secondary" disabled={!offset} onClick={()=>setOffset(offset-pageSize)}>Назад</button>
      <button type="button" className="button secondary" disabled={!report.has_more} onClick={()=>setOffset(offset+pageSize)}>Далі</button>
    </div>}
  </section>;
}
