import {ProLock,useProAccess} from './ProInterest';
import type {ProFeature,ProSource} from './ProInterest';

export function SchoolAccessNotice({feature,source}:{feature?:ProFeature;source?:ProSource}={}) {
  const access=useProAccess();
  return <p>Потрібен доступ PRO. {access.locked&&feature&&source?
    <button type="button" className="button secondary" aria-haspopup="dialog" onClick={()=>access.open(feature,source)}>Дізнатися про PRO <ProLock/></button>:
    <a href="#parameters">Активувати в кабінеті</a>}</p>;
}
