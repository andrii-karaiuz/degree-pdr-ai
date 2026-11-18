const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const M=require('../review-ui/model.js');
const root=path.resolve(__dirname,'../..');
const extract=p=>JSON.parse(fs.readFileSync(p,'utf8').match(/<script id="review-data" type="application\/json">([\s\S]*?)<\/script>/)[1]);
const D=extract(path.join(root,'database/review-ui/index.html'));
const old=extract(path.join(root,'database/generated/review-editorial/20261116/before/index.html'));
test('all 468 source IDs persist and current corrected keys are used',()=>{
 assert.equal(D.questions.length,468);assert.deepEqual(D.questions.map(q=>q.id),old.questions.map(q=>q.id));
 for(const [key,n] of [['33:293',5],['56:17',1],['53:37',3]])assert.deepEqual(D.questions.find(q=>q.source_key===key).options.filter(o=>o.is_correct).map(o=>o.ordinal),[n]);
});
test('approved manual texts and notes survive exact old-snapshot migration',()=>{
 const s=M.blankState(old);for(const q of old.questions){const d=s.decisions[q.id];d.status='approved';d.final_explanation='Моя погоджена редакція '+q.source_key;d.notes='Особиста примітка';d.updated_at='2026-11-16T00:00:00.000Z';}
 const migrated=M.importEnvelope(D,M.exportEnvelope(old,s));
 for(const q of D.questions){const d=migrated.decisions[q.id];assert.equal(d.status,'approved');assert.equal(d.final_explanation,'Моя погоджена редакція '+q.source_key);assert.equal(d.notes,'Особиста примітка');assert.equal(d.question_sha256,q.question_sha256);}
});
test('only unedited old defaults are refreshed, conflicting or missing explanations cannot be newly approved',()=>{
 const s=M.blankState(old),m=M.importEnvelope(D,M.exportEnvelope(old,s));
 for(const q of D.questions)assert.equal(m.decisions[q.id].final_explanation,M.initialText(q));
 assert.equal(M.canApprove(D.questions.find(q=>q.source_key==='53:37')),false);
 assert.equal(M.canApprove(D.questions.find(q=>q.source_key==='56:17')),true);
 for(const q of D.questions.filter(q=>!q.proposal.text))assert.equal(M.canApprove(q),false);
});
test('JSON and CSV explicitly retain publication blocks while preserving prior decisions',()=>{
 const s=M.blankState(D);const q=D.questions.find(q=>q.source_key==='53:37');s.decisions[q.id].status='approved';
 const envelope=M.exportEnvelope(D,s);assert(envelope.payload.publication_blocks.some(x=>x.question_id===q.id));
 assert.equal(M.importEnvelope(D,envelope).decisions[q.id].status,'approved');assert(M.exportCSV(D,s).includes('publication_blocked'));
});
test('ready proposals contain learner text and pending cards never show old technical notes as proposals',()=>{
 for(const q of D.questions){if(q.proposal.text){assert(!/Нормативні положення|Збережена відповідь у банку|Це робоча довідка/.test(q.proposal.text));assert(q.proposal.text.split('\n\n').length>=3);}else assert.equal(q.proposal.complete,false);}
});

test('all packets have an individual disposition and data.json agrees with offline HTML',()=>{
 const progress=JSON.parse(fs.readFileSync(path.join(root,'database/generated/review-editorial/20261116/progress.json'),'utf8'));
 assert.equal(progress.individually_processed,468);assert.equal(progress.completed_packets,16);
 assert.equal(progress.counts.awaiting_content_review,0);
 assert.deepEqual(D,JSON.parse(fs.readFileSync(path.join(root,'database/review-ui/data.json'),'utf8')));
 for(const q of D.questions)if(q.approval_blocked)assert(q.editorial_notes?.trim());
});

test('the six discussed examples retain their exact original proposed texts',()=>{
 for(const key of ['2:23','10:18','12:4','15:3','15:49','33:149']){
  assert.equal(D.questions.find(q=>q.source_key===key).proposal.text,old.questions.find(q=>q.source_key===key).proposal.text);
 }
});

test('newer corrected-key snapshots refresh untouched defaults but preserve manual work',()=>{
 const prior=structuredClone(D),q=prior.questions.find(q=>q.source_key==='56:17');
 q.proposal.text=D.compatibility.previous_snapshots[q.id].initial_texts.find(t=>t!==q.proposal.text);
 assert.equal(typeof q.proposal.text,'string');
 const seed=M.blankState(prior),fresh=M.importEnvelope(D,M.exportEnvelope(prior,seed));
 assert.equal(fresh.decisions[q.id].final_explanation,M.initialText(D.questions.find(x=>x.id===q.id)));
 for(const status of ['approved','rework','unreviewed']){
  const edited=structuredClone(seed);Object.assign(edited.decisions[q.id],{status,final_explanation:'Моя ручна редакція',notes:'Зберегти',updated_at:'2026-11-16T00:00:00.000Z'});
  const result=M.importEnvelope(D,M.exportEnvelope(prior,edited)).decisions[q.id];
  assert.equal(result.status,status);assert.equal(result.final_explanation,'Моя ручна редакція');assert.equal(result.notes,'Зберегти');
 }
});

test('arbitrary snapshot changes remain rejected even with a recomputed envelope checksum',()=>{
 const e=M.exportEnvelope(D,M.blankState(D));e.payload.decisions[0].question_sha256='0'.repeat(64);
 e.sha256=M.sha256(M.canonical(e.payload));assert.throws(()=>M.importEnvelope(D,e));
});

test('a known legacy storage ID does not permit importing a forged question snapshot',()=>{
 const legacy=JSON.parse(fs.readFileSync(path.join(root,'database/generated/expert-review/20261114/interactive-review/questions.json'),'utf8'));
 const e=M.exportEnvelope(legacy,M.blankState(legacy));e.payload.decisions[0].state_sha256='f'.repeat(64);
 e.sha256=M.sha256(M.canonical(e.payload));assert.throws(()=>M.importEnvelope(D,e));
});
