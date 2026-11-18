/* Offline review format. No dependencies, networking or database operations. */
(function(root,factory){const api=factory();if(typeof module==='object'&&module.exports)module.exports=api;else root.ReviewModel=api;})(typeof globalThis==='object'?globalThis:this,function(){
 'use strict';
 const FORMAT='degree-pdr-review-decisions/1';
 const STATUSES=['unreviewed','approved','rework','pending','expert'];
 const FIELDS=['question_id','source_key','question_sha256','state_sha256','status','final_explanation','notes','viewed_at','updated_at'];
 const PERSONAL_FIELDS=['personal_answer_ordinal','personal_rationale','personal_recorded_at'];
 function decisionFields(q){return q.personal_review_enabled?[...FIELDS,...PERSONAL_FIELDS]:FIELDS;}
 function canonical(value){if(value===null||typeof value!=='object')return JSON.stringify(value);if(Array.isArray(value))return '['+value.map(canonical).join(',')+']';return '{'+Object.keys(value).sort().map(key=>JSON.stringify(key)+':'+canonical(value[key])).join(',')+'}';}
 // SHA-256 over UTF-8 works on file:// even without Web Crypto support.
 function sha256(text){
  const input=new TextEncoder().encode(text),length=Math.ceil((input.length+9)/64)*64,bytes=new Uint8Array(length);bytes.set(input);bytes[input.length]=128;
  const view=new DataView(bytes.buffer),bits=input.length*8;view.setUint32(length-8,Math.floor(bits/4294967296));view.setUint32(length-4,bits>>>0);
  const k=[0x428a2f98,0x71374491,0xb5c0fbcf,0xe9b5dba5,0x3956c25b,0x59f111f1,0x923f82a4,0xab1c5ed5,0xd807aa98,0x12835b01,0x243185be,0x550c7dc3,0x72be5d74,0x80deb1fe,0x9bdc06a7,0xc19bf174,0xe49b69c1,0xefbe4786,0x0fc19dc6,0x240ca1cc,0x2de92c6f,0x4a7484aa,0x5cb0a9dc,0x76f988da,0x983e5152,0xa831c66d,0xb00327c8,0xbf597fc7,0xc6e00bf3,0xd5a79147,0x06ca6351,0x14292967,0x27b70a85,0x2e1b2138,0x4d2c6dfc,0x53380d13,0x650a7354,0x766a0abb,0x81c2c92e,0x92722c85,0xa2bfe8a1,0xa81a664b,0xc24b8b70,0xc76c51a3,0xd192e819,0xd6990624,0xf40e3585,0x106aa070,0x19a4c116,0x1e376c08,0x2748774c,0x34b0bcb5,0x391c0cb3,0x4ed8aa4a,0x5b9cca4f,0x682e6ff3,0x748f82ee,0x78a5636f,0x84c87814,0x8cc70208,0x90befffa,0xa4506ceb,0xbef9a3f7,0xc67178f2];
  const h=[0x6a09e667,0xbb67ae85,0x3c6ef372,0xa54ff53a,0x510e527f,0x9b05688c,0x1f83d9ab,0x5be0cd19],w=new Uint32Array(64),rotate=(v,n)=>(v>>>n)|(v<<(32-n));
  for(let offset=0;offset<length;offset+=64){for(let i=0;i<16;i++)w[i]=view.getUint32(offset+i*4);for(let i=16;i<64;i++){const x=w[i-15],y=w[i-2];w[i]=((rotate(x,7)^rotate(x,18)^(x>>>3))+w[i-16]+(rotate(y,17)^rotate(y,19)^(y>>>10))+w[i-7])>>>0;}
   let [a,b,c,d,e,f,g,z]=h;for(let i=0;i<64;i++){const t1=(z+(rotate(e,6)^rotate(e,11)^rotate(e,25))+((e&f)^(~e&g))+k[i]+w[i])>>>0,t2=((rotate(a,2)^rotate(a,13)^rotate(a,22))+((a&b)^(a&c)^(b&c)))>>>0;z=g;g=f;f=e;e=(d+t1)>>>0;d=c;c=b;b=a;a=(t1+t2)>>>0;}[a,b,c,d,e,f,g,z].forEach((v,i)=>h[i]=(h[i]+v)>>>0);
  }return h.map(v=>v.toString(16).padStart(8,'0')).join('');
 }
 function initialText(q){return q.editorial_status?q.proposal.text||'':q.proposal.text||q.current.text||'';}
 function canApprove(q){return q.editorial_approval_enabled===true||!q.approval_blocked;}
 function canPublish(q,d){
  if(q.content_review)return q.content_review.status==='ready'&&sha256(d?.final_explanation??initialText(q))===q.content_review.text_sha256;
  return !q.approval_blocked;
 }
 function emptyDecision(q){return {question_id:q.id,source_key:q.source_key,question_sha256:q.question_sha256,state_sha256:q.state_sha256,status:'unreviewed',final_explanation:initialText(q),notes:'',viewed_at:null,updated_at:null,...(q.personal_review_enabled?{personal_answer_ordinal:null,personal_rationale:'',personal_recorded_at:null}:{})};}
 function blankState(dataset){return {decisions:Object.fromEntries(dataset.questions.map(q=>[q.id,dataset.initial_decisions?.[q.id]?validateDecision(dataset.initial_decisions[q.id],q):emptyDecision(q)])),last_question_id:dataset.questions.some(q=>q.id===dataset.initial_last_question_id)?dataset.initial_last_question_id:dataset.questions[0].id};}
 function isRecord(value){return value!==null&&typeof value==='object'&&!Array.isArray(value);}
 function exactKeys(value,keys){return isRecord(value)&&Object.keys(value).length===keys.length&&keys.every(key=>Object.prototype.hasOwnProperty.call(value,key));}
 function timestamp(value){return value===null||typeof value==='string'&&/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$/.test(value)&&Number.isFinite(Date.parse(value));}
 function validateDecision(value,q){
  if(!exactKeys(value,decisionFields(q)))throw Error('Некоректні поля рішення.');
  for(const key of ['question_id','source_key','question_sha256','state_sha256']){const expected=key==='question_id'?q.id:q[key];if(value[key]!==expected)throw Error('Запитання або його знімок не збігається: '+q.source_key);}
  if(!STATUSES.includes(value.status))throw Error('Невідомий статус рішення.');
  if(typeof value.final_explanation!=='string'||value.final_explanation.length>100000||typeof value.notes!=='string'||value.notes.length>50000)throw Error('Некоректний або завеликий текст рішення.');
  if(!timestamp(value.viewed_at)||!timestamp(value.updated_at))throw Error('Некоректна дата рішення.');
  if(value.status==='approved'&&!value.final_explanation.trim())throw Error('Погоджене пояснення не може бути порожнім: '+q.source_key);
  if(q.personal_review_enabled){
   if(typeof value.personal_rationale!=='string'||value.personal_rationale.length>10000||!timestamp(value.personal_recorded_at))throw Error('Некоректне обґрунтування особистої позиції.');
   if(value.personal_answer_ordinal!==null&&!q.options.some(o=>o.ordinal===value.personal_answer_ordinal))throw Error('Невідомий варіант особистого рішення.');
   if(value.personal_recorded_at!==null&&(value.personal_answer_ordinal===null||value.personal_rationale.trim().length<25))throw Error('Особисте рішення потребує варіанта та змістовного обґрунтування від 25 символів.');
  }
  return {...value};
 }
 function exportEnvelope(dataset,state,now=new Date().toISOString()){
  const payload={dataset_id:dataset.dataset_id,question_count:dataset.questions.length,exported_at:now,last_question_id:state.last_question_id,
   decisions:dataset.questions.map(q=>validateDecision(state.decisions[q.id]||emptyDecision(q),q))};
  if(dataset.editorial_revision)payload.publication_blocks=dataset.questions.filter(q=>!canPublish(q,state.decisions[q.id])).map(q=>({question_id:q.id,reason:q.content_review?'changed_text_requires_content_review':q.editorial_status}));
  return {format:FORMAT,payload,sha256:sha256(canonical(payload))};
 }
 function importEnvelope(dataset,envelope){
  if(!exactKeys(envelope,['format','payload','sha256'])||envelope.format!==FORMAT)throw Error('Це не файл рішень цієї сторінки.');
  const payload=envelope.payload;
  if(!exactKeys(payload,['dataset_id','question_count','exported_at','last_question_id','decisions',...(Object.hasOwn(payload,'publication_blocks')?['publication_blocks']:[])]))throw Error('Пошкоджена структура файлу.');
  if(typeof envelope.sha256!=='string'||envelope.sha256!==sha256(canonical(payload)))throw Error('Контрольна сума не збігається. Файл змінений або пошкоджений.');
  const knownDataset=payload.dataset_id===dataset.dataset_id||(dataset.compatibility?.previous_dataset_ids||[]).includes(payload.dataset_id);
  if(!knownDataset||payload.question_count!==dataset.questions.length)throw Error('Файл належить іншому набору або редакції запитань.');
  if(!timestamp(payload.exported_at)||payload.exported_at===null||!Array.isArray(payload.decisions)||payload.decisions.length!==dataset.questions.length)throw Error('Файл має містити всі рішення та коректну дату експорту.');
  const byId=new Map(dataset.questions.map(q=>[q.id,q])),result=Object.create(null),seen=new Set();
  for(const item of payload.decisions){if(!isRecord(item)||!byId.has(item.question_id)||seen.has(item.question_id))throw Error('Невідомий або повторений ID запитання.');seen.add(item.question_id);const q=byId.get(item.question_id),old=dataset.compatibility?.previous_snapshots?.[String(q.id)];let migrated=item;
   const currentMatch=item.question_sha256===q.question_sha256&&item.state_sha256===q.state_sha256;
   const knownMatch=old&&[{question_sha256:old.question_sha256,state_sha256:old.state_sha256},...(old.snapshots||[])].some(s=>item.question_sha256===s.question_sha256&&item.state_sha256===s.state_sha256);
   if(knownMatch||currentMatch){migrated={...item,question_sha256:q.question_sha256,state_sha256:q.state_sha256};if(old&&item.status==='unreviewed'&&item.updated_at===null&&(old.initial_texts||[old.initial_text]).includes(item.final_explanation)&&!item.notes)migrated.final_explanation=initialText(q);
    const rejected=dataset.compatibility?.refresh_rejected_baselines?.[String(q.id)];
    // Only a byte-identical known rejected baseline is refreshed; retain its
    // original text in the dataset's version history. Later edits/approvals win.
    if(rejected&&decisionFields(q).filter(k=>k!=='viewed_at').every(k=>item[k]===rejected[k]))migrated.final_explanation=initialText(q);
   }
   result[item.question_id]=validateDecision(migrated,q);}
  if(!byId.has(payload.last_question_id))throw Error('Невідоме останнє запитання.');
  return {decisions:result,last_question_id:payload.last_question_id};
 }
 function changed(q,d){const empty=emptyDecision(q);return ['status','final_explanation','notes','viewed_at','updated_at',...(q.personal_review_enabled?PERSONAL_FIELDS:[])].some(key=>d[key]!==empty[key]);}
 function merge(dataset,current,incoming,preferIncoming=false){
  const result={decisions:{...current.decisions},last_question_id:incoming.last_question_id};let conflicts=0,applied=0;
  for(const q of dataset.questions){const local=current.decisions[q.id]||emptyDecision(q),remote=incoming.decisions[q.id]||emptyDecision(q);if(!changed(q,remote))continue;
   const keys=['status','final_explanation','notes',...(q.personal_review_enabled?PERSONAL_FIELDS:[])],empty=emptyDecision(q),localEdited=keys.some(k=>local[k]!==empty[k]),remoteEdited=keys.some(k=>remote[k]!==empty[k]);
   if(!remoteEdited&&localEdited){if(!local.viewed_at&&remote.viewed_at)result.decisions[q.id]={...local,viewed_at:remote.viewed_at};continue;}
   const conflict=localEdited&&keys.some(k=>local[k]!==remote[k]);if(conflict)conflicts++;
   if(!conflict||preferIncoming){result.decisions[q.id]={...remote};applied++;}
  }return {state:result,conflicts,applied};
 }
 function filter(dataset,state,{query='',topic='',issue='',status='all'}={}){
  const normalized=query.trim().toLocaleLowerCase('uk').replace(/^№\s*/,'');
  return dataset.questions.filter(q=>{
   const d=state.decisions[q.id]||emptyDecision(q);
   if(normalized&&!q.source_key.toLocaleLowerCase('uk').includes(normalized)&&String(q.id)!==normalized)return false;
   if(topic&&q.topic.code!==topic||issue&&!q.issues.includes(issue))return false;
   if(status==='unreviewed'&&d.status!=='unreviewed')return false;
   if(status==='expert'&&!(d.status==='expert'||q.needs_expert&&d.status!=='approved'))return false;
   if(['approved','rework','pending'].includes(status)&&d.status!==status)return false;
   return true;
  });
 }
 function stats(dataset,state){const result={total:dataset.questions.length,viewed:0,approved:0,rework:0,pending:0,expert:0,decided:0};for(const q of dataset.questions){const d=state.decisions[q.id]||emptyDecision(q);if(d.viewed_at)result.viewed++;if(d.status!=='unreviewed'){result.decided++;result[d.status]++;}}return result;}
 function csvCell(value){let s=String(value??'');if(/^[\s]*[=+\-@\t\r]/.test(s))s="'"+s;return '"'+s.replace(/"/g,'""')+'"';}
 function exportCSV(dataset,state){const keys=[...FIELDS,...(dataset.questions.some(q=>q.personal_review_enabled)?PERSONAL_FIELDS:[]),...(dataset.editorial_revision?['publication_blocked','publication_block_reason']:[])];return '\ufeff'+[keys.map(csvCell).join(';'),...dataset.questions.map(q=>{const decision=validateDecision(state.decisions[q.id]||emptyDecision(q),q),d={...decision,publication_blocked:!canPublish(q,decision),publication_block_reason:!canPublish(q,decision)?(q.content_review?'changed_text_requires_content_review':q.editorial_status):''};return keys.map(k=>csvCell(d[k])).join(';');})].join('\r\n')+'\r\n';}
 return {FORMAT,STATUSES,canonical,sha256,initialText,emptyDecision,blankState,exportEnvelope,importEnvelope,merge,filter,stats,exportCSV,validateDecision,canApprove,canPublish};
});
