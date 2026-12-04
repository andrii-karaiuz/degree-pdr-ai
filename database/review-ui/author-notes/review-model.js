/* Offline editorial decisions only. No API, database or publication methods. */
(function(root,factory){
  const shared=typeof module==='object'&&module.exports?require('../model.js'):root.ReviewModel;
  const api=factory(shared);if(typeof module==='object'&&module.exports)module.exports=api;else root.AuthorNoteReview=api;
})(typeof globalThis==='object'?globalThis:this,function(shared){
  'use strict';
  const FORMAT='degree-pdr-author-note-decisions/1';
  const statuses=new Set(['unreviewed','approved','rejected']);
  const fields=['question_id','source_key','question_sha256','explanation_sha256','basis_sha256','proposed_note_sha256','status','note_text','reviewer_comment','updated_at'];
  function fail(message){throw Error(message);}
  function object(value){return !!value&&typeof value==='object'&&!Array.isArray(value);}
  function hash(value){return shared.sha256(shared.canonical(value));}
  function blank(q){return {question_id:q.id,source_key:q.source_key,question_sha256:q.question_sha256,explanation_sha256:q.explanation_sha256,basis_sha256:q.basis_sha256,proposed_note_sha256:q.proposed_note_sha256,status:'unreviewed',note_text:q.proposed_note,reviewer_comment:'',updated_at:null};}
  function fresh(data){return Object.fromEntries(data.records.map(q=>[String(q.id),blank(q)]));}
  function validateDecision(q,r){
    if(!object(r)||Object.keys(r).sort().join('|')!==[...fields].sort().join('|'))fail('Невірні поля рішення.');
    const base=blank(q);for(const key of ['question_id','source_key','question_sha256','explanation_sha256','basis_sha256','proposed_note_sha256'])if(r[key]!==base[key])fail('Змінилося запитання, пояснення або джерельна основа: '+q.source_key);
    if(!statuses.has(r.status)||typeof r.note_text!=='string'||r.note_text.length>6000||typeof r.reviewer_comment!=='string'||r.reviewer_comment.length>6000)fail('Невірне рішення: '+q.source_key);
    if(r.status==='approved'&&!r.note_text.trim())fail('Порожню примітку погодити не можна.');
    if(r.updated_at!==null&&(typeof r.updated_at!=='string'||!/^\d{4}-\d\d-\d\dT/.test(r.updated_at)||!Number.isFinite(Date.parse(r.updated_at))))fail('Невірна дата рішення.');
    if(r.status!=='unreviewed'&&r.updated_at===null)fail('Для рішення потрібна дата.');
    return {...r};
  }
  function envelope(data,state,currentId=null){
    const decisions=data.records.map(q=>validateDecision(q,state[String(q.id)]));
    const payload={dataset_id:data.dataset_id,edition:data.edition,purpose:'editorial_review_only',published:false,current_question_id:currentId,decisions};
    return {format:FORMAT,payload,sha256:hash(payload)};
  }
  function validate(data,input){
    if(!object(input)||input.format!==FORMAT||!object(input.payload)||input.sha256!==hash(input.payload))fail('Невірний формат або контрольна сума JSON.');
    const p=input.payload;
    if(Object.keys(p).sort().join('|')!==['dataset_id','edition','purpose','published','current_question_id','decisions'].sort().join('|'))fail('Невірні поля експорту.');
    if(p.dataset_id!==data.dataset_id||p.edition!==data.edition||p.purpose!=='editorial_review_only'||p.published!==false)fail('JSON належить до іншої редакції перегляду.');
    if(!Array.isArray(p.decisions)||p.decisions.length!==data.records.length)fail('Неповний набір рішень.');
    const byId=new Map(data.records.map(q=>[q.id,q])),seen=new Set(),state={};
    for(const row of p.decisions){const q=byId.get(row.question_id);if(!q||seen.has(q.id))fail('Невідоме або повторене запитання.');seen.add(q.id);state[String(q.id)]=validateDecision(q,row);}
    if(p.current_question_id!==null&&!byId.has(p.current_question_id))fail('Невідоме поточне запитання.');
    return {state,currentId:p.current_question_id};
  }
  function decide(q,state,status){
    if(!['approved','rejected'].includes(status))fail('Невідоме рішення.');
    const row={...state[String(q.id)],status,updated_at:new Date().toISOString()};
    state[String(q.id)]=validateDecision(q,row);return row;
  }
  function edit(q,state,text,comment){
    const old=state[String(q.id)],changed=old.note_text!==text;
    state[String(q.id)]=validateDecision(q,{...old,note_text:text,reviewer_comment:comment,status:changed?'unreviewed':old.status,updated_at:new Date().toISOString()});
  }
  function merge(data,local,remote){
    const result=structuredClone(local),conflicts=[];
    for(const q of data.records){const id=String(q.id),a=result[id],b=remote[id];if(hash(a)===hash(b))continue;
      if(a.status==='unreviewed'&&a.note_text===q.proposed_note&&!a.reviewer_comment)result[id]=structuredClone(b);
      else if(b.status!=='unreviewed'||b.note_text!==q.proposed_note||b.reviewer_comment)conflicts.push(q.source_key);
    }return {state:result,conflicts};
  }
  function stats(state){const n={approved:0,rejected:0,unreviewed:0};Object.values(state).forEach(r=>n[r.status]++);return n;}
  return {FORMAT,hash,blank,fresh,envelope,validate,decide,edit,merge,stats};
});
