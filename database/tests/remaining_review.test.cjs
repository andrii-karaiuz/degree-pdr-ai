const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const M=require('../review-ui/model.js');
const D=JSON.parse(fs.readFileSync('database/review-ui/manual-review-remaining.json','utf8'));
const original=JSON.parse(fs.readFileSync('database/review-ui/pdr-review-decisions-2026-11-17T14-27-46-807Z.json','utf8'));

test('remaining queue has exactly 94 unique records, no already approved question, and no empty proposal',()=>{
 assert.equal(D.questions.length,94);assert.equal(new Set(D.questions.map(q=>q.id)).size,94);
 const approved=new Set(original.payload.decisions.filter(d=>d.status==='approved').map(d=>d.question_id));
 for(const q of D.questions){assert(!approved.has(q.id));assert(q.proposal.text.length>100);assert(q.proposal.text.split('\n\n').length>=2);assert(q.sources.some(s=>s.source_url?.startsWith('https://')));}
 assert.equal(D.questions.filter(q=>q.approval_blocked).length,86);assert.equal(D.questions.filter(q=>q.editorial_status==='conflict').length,57);
});
test('original rejection, notes and prior exact manual text are preserved with the new version',()=>{
 const q=D.questions.find(q=>q.source_key==='51:41'),seed=M.blankState(D).decisions[q.id];
 const old=original.payload.decisions.find(d=>d.question_id===q.id);
 assert.equal(seed.status,'rework');assert.equal(q.previous_editor_decision.final_explanation,old.final_explanation);assert.equal(seed.notes,old.notes);
 assert.equal(seed.final_explanation,q.proposal.text);
});
test('personal key positions survive JSON/CSV without changing the content publication assessment',()=>{
 const q=D.questions.find(q=>q.source_key==='53:37'),s=M.blankState(D),d=s.decisions[q.id];
 Object.assign(d,{personal_answer_ordinal:3,personal_rationale:'Моє аргументоване особисте рішення для перевірки.',personal_recorded_at:'2026-11-17T15:00:00.000Z',status:'expert'});
 assert.equal(M.canApprove(q),true);const exported=M.exportEnvelope(D,s),r=M.importEnvelope(D,exported);
 assert.deepEqual(r.decisions[q.id],d);assert(!exported.payload.publication_blocks.some(b=>b.question_id===q.id));
 assert(M.exportCSV(D,s).includes('personal_rationale'));
});
test('all 94 editorial approvals are enabled, but unknown edited prose retains its publication hold',()=>{
 const s=M.blankState(D);for(const q of D.questions){assert(M.canApprove(q));assert(M.canPublish(q,s.decisions[q.id]));}
 const q=D.questions.find(q=>q.source_key==='54:14');Object.assign(s.decisions[q.id],{status:'approved',final_explanation:'Помилково змінений текст.'});
 const e=M.exportEnvelope(D,s);assert(e.payload.publication_blocks.some(b=>b.question_id===q.id));assert(M.canApprove(q));
});
test('all learner texts are substantive, contain no editorial instructions and match their content proof',()=>{
 for(const q of D.questions){assert(q.proposal.text.length>500,q.source_key);assert(q.proposal.text.split('\n\n').length>=3,q.source_key);
  assert(!/погоджен|публіку|потрібно вирішити|\*\*/iu.test(q.proposal.text),q.source_key);
  assert.equal(M.sha256(q.proposal.text),q.content_review.text_sha256);
 }
 assert(D.questions.find(q=>q.source_key==='43:34').proposal.text.includes('№2'));
 assert(D.questions.find(q=>q.source_key==='54:14').proposal.text.includes('понад 5 т'));
});
test('previous local defaults refresh, while later manual edits and approvals remain exact',()=>{
 const before=structuredClone(D);delete before.compatibility;
 for(const q of before.questions){q.proposal.text=q.previous_proposals.at(-1).text;delete q.content_review;delete q.editorial_approval_enabled;before.initial_decisions[q.id]=q.previous_editor_decision;}
 const oldState=M.blankState(before),q=before.questions[7];
 Object.assign(oldState.decisions[q.id],{status:'approved',final_explanation:'Моя індивідуальна ручна редакція зберігається точно.',updated_at:'2026-11-17T16:12:00.000Z'});
 const migrated=M.importEnvelope(D,M.exportEnvelope(before,oldState));
 assert.equal(migrated.decisions[q.id].final_explanation,oldState.decisions[q.id].final_explanation);
 assert.equal(migrated.decisions[before.questions[0].id].final_explanation,D.questions[0].proposal.text);
});
test('personal decisions without a real option and substantive reasoning are rejected atomically',()=>{
 const q=D.questions.find(q=>q.approval_blocked);
 for(const data of [{personal_answer_ordinal:999,personal_rationale:'Аргументоване рішення понад двадцять п’ять символів.'},{personal_answer_ordinal:1,personal_rationale:'Так'}]){
  const s=M.blankState(D);Object.assign(s.decisions[q.id],data,{personal_recorded_at:'2026-11-17T15:00:00.000Z'});
  assert.throws(()=>M.exportEnvelope(D,s));
 }
});
test('edited personal positions participate in merge conflict protection',()=>{
 const q=D.questions.find(q=>q.approval_blocked),local=M.blankState(D),remote=M.blankState(D);
 Object.assign(local.decisions[q.id],{personal_answer_ordinal:1,personal_rationale:'Моя локальна аргументована позиція зберігається.',personal_recorded_at:'2026-11-17T15:00:00.000Z'});
 Object.assign(remote.decisions[q.id],{personal_answer_ordinal:2,personal_rationale:'Інша позиція з імпортованого файлу для перевірки.',personal_recorded_at:'2026-11-17T15:01:00.000Z'});
 const result=M.merge(D,local,remote);assert.equal(result.conflicts,1);assert.equal(result.state.decisions[q.id].personal_answer_ordinal,1);
});
