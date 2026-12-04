const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const crypto=require('node:crypto');
const M=require('../review-ui/author-notes/review-model.js');
const root=path.resolve(__dirname,'../..');
const dir=path.join(root,'database/review-ui/author-notes');
const D=JSON.parse(fs.readFileSync(path.join(dir,'data.json'),'utf8'));
const digest=text=>crypto.createHash('sha256').update(text).digest('hex');
const fresh=()=>M.fresh(D);
const exported=()=>M.envelope(D,fresh(),D.records[0].id);
function resign(e){e.sha256=M.hash(e.payload);return e;}

test('66 audited questions have exactly one disposition, only 54 enter approval',()=>{
 assert.equal(D.scope,66);assert.equal(D.records.length,54);assert.equal(D.exclusions.length,12);
 const ids=[...D.records,...D.exclusions].map(q=>q.source_key);
 assert.equal(new Set(ids).size,66);
 for(const key of ['53:37','53:39','54:24']){
  assert(D.exclusions.some(q=>q.source_key===key));assert(!D.records.some(q=>q.source_key===key));
 }
 assert.equal(D.published,false);assert.equal(D.database_writes,0);
});

test('HTML contains the complete same dataset; every note has facts, sources and an official answer',()=>{
 const html=fs.readFileSync(path.join(dir,'index.html'),'utf8');
 const embedded=JSON.parse(html.match(/<script id="dataset" type="application\/json">([\s\S]*?)<\/script>/)[1]);
 assert.deepEqual(embedded,D);
 for(const q of D.records){
  assert(q.body.length>15);assert(q.proposed_note.length>=180);assert(q.current_rule.length>40);
  assert(!/\*\*|<[^>]+>|Пояснення ще не підготовлено/.test(q.proposed_note));
  assert.equal(digest(q.proposed_note),q.proposed_note_sha256);
  assert.equal(M.hash(q.verification),q.basis_sha256);
  assert.equal(q.options.filter(o=>o.is_correct).length,1);
  assert.deepEqual(q.options.filter(o=>o.is_correct).map(o=>o.ordinal),[q.official_answer.ordinal]);
  assert(q.official_answer.pdf_page>=1&&q.official_answer.pdf_page<=11);
  assert.equal(q.published,false);assert.equal(q.approval_required,true);
  assert.equal(q.verification.independent_expert_confirmation,false);
  for(const id of q.source_ids){
   assert(D.sources[id].url.startsWith('https://'));
   assert.equal(M.hash(D.sources[id]),q.verification.sources_sha256[id]);
  }
 }
});

test('archived original images and source files match their exact hashes',()=>{
 for(const q of D.records)for(const im of q.images){
  const filename=path.resolve(dir,im.path);assert(filename.startsWith(root+path.sep));
  assert.equal(digest(fs.readFileSync(filename)),im.sha256);
 }
 for(const source of Object.values(D.sources))if(source.local_path){
  const filename=path.resolve(dir,source.local_path.split('#')[0]);assert(filename.startsWith(root+path.sep));
  assert.equal(digest(fs.readFileSync(filename)),source.local_sha256);
 }
});

test('new state never automatically approves or publishes any note',()=>{
 assert.deepEqual(M.stats(fresh()),{approved:0,rejected:0,unreviewed:54});
 const e=exported();assert.equal(e.payload.published,false);assert.equal(e.payload.purpose,'editorial_review_only');
});

test('approval, rejection and exact Unicode manual text survive JSON round trip',()=>{
 const s=fresh(),[a,b,c]=D.records;
 M.decide(a,s,'approved');M.decide(b,s,'rejected');
 const note='Мій остаточний текст: п’ять років.\nДругий абзац із «лапками».\n';
 M.edit(c,s,note,'Моє зауваження');M.decide(c,s,'approved');
 const round=M.validate(D,JSON.parse(JSON.stringify(M.envelope(D,s,c.id))));
 assert.deepEqual(round.state,s);assert.equal(round.currentId,c.id);assert.equal(round.state[c.id].note_text,note);
});

test('changing an approved note requires a new approval; comment alone keeps it',()=>{
 const s=fresh(),q=D.records[0];M.decide(q,s,'approved');
 M.edit(q,s,q.proposed_note,'Редакторський коментар');assert.equal(s[q.id].status,'approved');
 M.edit(q,s,q.proposed_note+' Уточнення.','Редакторський коментар');assert.equal(s[q.id].status,'unreviewed');
});

test('empty notes cannot be approved, and unsupported publication fields are rejected',()=>{
 const s=fresh(),q=D.records[0];M.edit(q,s,'  ','');assert.throws(()=>M.decide(q,s,'approved'));
 const e=exported();e.payload.decisions[0].published=true;resign(e);assert.throws(()=>M.validate(D,e));
});

test('checksum mismatch or changed edition is rejected',()=>{
 const e=exported();e.payload.decisions[0].note_text+=' tampered';assert.throws(()=>M.validate(D,e));
 const other=exported();other.payload.edition+=' changed';resign(other);assert.throws(()=>M.validate(D,other));
});

test('question, explanation, source basis and original note snapshot changes are rejected even if re-signed',()=>{
 for(const field of ['question_sha256','explanation_sha256','basis_sha256','proposed_note_sha256']){
  const e=exported();e.payload.decisions[0][field]='0'.repeat(64);resign(e);assert.throws(()=>M.validate(D,e));
 }
});

test('unknown, missing, duplicate questions and unsupported decisions fail the whole import',()=>{
 for(const mutate of [e=>e.payload.decisions.pop(),e=>e.payload.decisions[0].question_id=-1,
  e=>e.payload.decisions[0]=e.payload.decisions[1],e=>e.payload.decisions[0].status='published']){
  const e=exported();mutate(e);resign(e);assert.throws(()=>M.validate(D,e));
 }
});

test('publication claims, invalid timestamps or unknown current question are rejected',()=>{
 for(const mutate of [e=>e.payload.published=true,e=>e.payload.current_question_id=-1,
  e=>e.payload.decisions[0].updated_at='invalid',e=>e.payload.decisions[0].status='approved']){
  const e=exported();mutate(e);resign(e);assert.throws(()=>M.validate(D,e));
 }
});

test('reimport is idempotent and keeps local decisions/manual edits on conflict',()=>{
 const local=fresh(),remote=fresh(),[a,b,c]=D.records;
 M.edit(a,local,'Мій власний текст','Коментар');M.decide(a,local,'approved');
 M.decide(a,remote,'rejected');M.decide(b,remote,'approved');M.edit(c,remote,'Редакція в іншому браузері','');
 const once=M.merge(D,local,remote);assert.deepEqual(once.conflicts,[a.source_key]);
 assert.deepEqual(once.state[a.id],local[a.id]);assert.deepEqual(once.state[b.id],remote[b.id]);
 const twice=M.merge(D,once.state,remote);assert.deepEqual(twice.state,once.state);
 assert.equal(local[b.id].status,'unreviewed');
});

test('the disputed original and archived official key are explicitly kept separate from DB key',()=>{
 const audit=JSON.parse(fs.readFileSync(path.join(dir,'audit-53-37.json'),'utf8'));
 assert.equal(audit.postgres_key_unchanged,3);assert.equal(audit.status,'disputed_original_awaiting_owner_copy');
 assert.equal(audit.author_note_prepared,false);assert.equal(audit.database_writes,0);
});
