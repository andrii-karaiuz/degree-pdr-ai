const {test}=require('node:test'),assert=require('node:assert/strict');
const M=require('../review-ui/ranking-model.js'),H=require('../review-ui/model.js');
const bank={manifest_id:'synthetic',baseline_main_sha256:'synthetic-main',required_main:2,questions:[1,2,3,4].map(id=>({id,source_key:`53:${id}`,question_sha256:String(id).repeat(64),body:`Synthetic ${id}`,options:[{body:'A'},{body:'B'}],images:[],existing_main:id===4}))};
const file={name:'synthetic.txt',sha256:'a'.repeat(64)};
test('maps exact numbers, filters main duplicates and never guesses partial prose',()=>{
 const state=M.resolve(bank,[{source_key:'53.1'},{source_key:'53: 1'},'53 2','53:4',{body:'Synthetic 3'},'bad'],file);
 assert.equal(state.candidates.length,2);assert.equal(state.candidates[0].sources.length,2);assert.equal(state.excluded.length,1);assert.equal(state.issues.length,2);
 assert.deepEqual(M.stats(state),{main:0,author:0,rejected:0,unreviewed:2});
});
test('conflicting identifiers, options and images are held for review',()=>{
 for(const r of [{question_id:1,source_key:'53:2'},{source_key:'53:1',options:['B','A']},{source_key:'53:1',images:['wrong']}]){
  const s=M.resolve(bank,[r],file);assert.equal(s.candidates.length,0);assert.equal(s.issues.length,1);
 }
});
test('caps main choices and exports only approved ones',()=>{
 const s=M.resolve(bank,['53:1','53:2','53:3'],file);
 assert.throws(()=>M.envelope(bank,s,'approved'));
 M.decide(bank,s,'1','main');M.decide(bank,s,'2','main');assert.throws(()=>M.decide(bank,s,'3','main'));
 M.decide(bank,s,'3','author');assert.equal(M.stats(s).author,1);
 let out=M.envelope(bank,s,'approved');assert.equal(out.payload.decisions.length,3);assert.deepEqual(M.stats(M.validate(bank,out)),M.stats(s));
 M.decide(bank,s,'3','rejected');out=M.envelope(bank,s,'approved');assert.equal(out.payload.candidates.length,2);assert.equal(out.payload.decisions.length,2);
});
test('caps new school choices at 100 and preserves legacy over-capacity drafts',()=>{
 const many={...bank,required_main:0,questions:Array.from({length:102},(_,i)=>({...bank.questions[0],id:i+1,source_key:`99:${i+1}`,existing_main:false}))};
 const s=M.resolve(many,many.questions.map(q=>q.source_key),file);
 for(let i=1;i<=100;i++)M.decide(many,s,String(i),'author');
 assert.throws(()=>M.decide(many,s,'101','author'),/100/);
 M.decide(many,s,'1','rejected');M.decide(many,s,'101','author');
 assert.equal(M.stats(s).author,100);assert.equal(M.envelope(many,s,'approved').payload.candidates.length,100);
 s.decisions['1']={decision:'author',updated_at:new Date().toISOString()};
 const restored=M.validate(many,M.envelope(many,s));assert.equal(M.stats(restored).author,101);
 assert.throws(()=>M.envelope(many,restored,'approved'),/100/);
});
test('detects tampering, stale questions, duplicates and over-capacity imports',()=>{
 const s=M.resolve(bank,['53:1','53:2'],file);M.decide(bank,s,'1','main');M.decide(bank,s,'2','main');const original=M.envelope(bank,s,'approved');
 const altered=structuredClone(original);altered.payload.required_main=99;assert.throws(()=>M.validate(bank,altered));
 const duplicate=structuredClone(original);duplicate.payload.candidates[1]=duplicate.payload.candidates[0];duplicate.sha256=H.sha256(H.canonical(duplicate.payload));assert.throws(()=>M.validate(bank,duplicate));
 const stale=structuredClone(bank);stale.questions[0].question_sha256='b'.repeat(64);assert.throws(()=>M.validate(stale,original));
});
test('reloading a candidate file preserves prior decisions on identical snapshots',()=>{
 const s=M.resolve(bank,['53:1','53:2'],file);M.decide(bank,s,'1','main');M.decide(bank,s,'2','rejected');
 const incoming=M.retainDecisions(bank,s,M.resolve(bank,['53:1','53:2','53:3'],file));
 assert.equal(incoming.decisions['1'].decision,'main');assert.equal(incoming.decisions['2'].decision,'rejected');assert.equal(incoming.decisions['3'].decision,'unreviewed');
});
function screenshot(q=bank.questions[0]){
 return {source_key:q.source_key,question_id:q.id,mapping_method:'reviewed_screenshot',body:q.body,
  options:q.options,images:[],screenshot_path:'../../generated/ranking-screens/20261118/source/IMG_synthetic.jpg',
  screenshot_sha256:'b'.repeat(64),archive_sha256:'c'.repeat(64),mapping_review:{status:'verified',
   method:'text_options_and_visual_image_review',question_sha256:q.question_sha256,
   question_text_checked:true,all_options_checked:true,image_checked:true,independent_expert_review:false}};
}
test('reviewed screenshot matching retains provenance while every editorial decision starts unreviewed',()=>{
 const state=M.resolve(bank,[screenshot(),screenshot()],file);
 assert.equal(state.candidates.length,1);assert.equal(state.candidates[0].mapping_method,'reviewed_screenshot');
 assert.equal(state.candidates[0].sources.length,2);assert.equal(state.decisions['1'].decision,'unreviewed');
 assert.equal(state.candidates[0].sources[0].screenshot_sha256,'b'.repeat(64));
 const roundtrip=M.validate(bank,M.envelope(bank,state));assert.deepEqual(roundtrip.candidates,state.candidates);
});
test('partial, ambiguous, unsafe or stale screenshot mappings cannot become selectable',()=>{
 for(const kind of ['partial','unsafe','missing-proof','changed-question','expert-claim']){
  const row=screenshot();
  if(kind==='partial'){row.mapping_status='needs_review';row.reason='The bottom option is hidden';}
  if(kind==='unsafe')row.screenshot_path='../../../../outside.jpg';
  if(kind==='missing-proof')delete row.mapping_review;
  if(kind==='changed-question')row.mapping_review.question_sha256='f'.repeat(64);
  if(kind==='expert-claim')row.mapping_review.independent_expert_review=true;
  const state=M.resolve(bank,[row],file);assert.equal(state.candidates.length,0,kind);assert.equal(state.issues.length,1,kind);
 }
 const state=M.resolve(bank,[screenshot()],file);const exported=M.envelope(bank,state);
 exported.payload.candidates[0].sources[0].mapping_review.all_options_checked=false;
 exported.sha256=H.sha256(H.canonical(exported.payload));assert.throws(()=>M.validate(bank,exported));
});
function video(q=bank.questions[0]){
 return {source_key:q.source_key,question_id:q.id,mapping_method:'reviewed_video_frame',
  youtube_id:'PgW2PEgoUnA',video_title:'Synthetic video evidence',video_position:1,start_seconds:35,
  frame_path:'../../generated/hardest-questions/PgW2PEgoUnA/frames/frame-00004.jpg',frame_sha256:'d'.repeat(64),
  mapping_review:{status:'verified',method:'frame_text_and_bank_image_review',question_sha256:q.question_sha256,
   question_text_checked:true,bank_record_checked:true,image_checked:true,independent_expert_review:false}};
}
test('new video merges sources by bank ID and preserves old JSON decisions',()=>{
 const old=M.resolve(bank,[screenshot()],file);M.decide(bank,old,'1','main');
 const exported=M.envelope(bank,old);const imported=M.validate(bank,exported);
 const incoming=M.resolve(bank,[screenshot(),video(),video(bank.questions[1])],{name:'combined.json',sha256:'f'.repeat(64)});
 M.retainDecisions(bank,imported,incoming);
 assert.equal(incoming.candidates.length,2);assert.equal(incoming.candidates[0].sources.length,2);
 assert.equal(incoming.decisions['1'].decision,'main');assert.equal(incoming.decisions['2'].decision,'unreviewed');
 assert.deepEqual(M.stats(M.validate(bank,M.envelope(bank,incoming))),M.stats(incoming));
});
test('video evidence rejects missing image checks, stale bank content, unsafe paths and invalid times',()=>{
 for(const key of ['image','stale','path','time']){
  const row=video();if(key==='image')row.mapping_review.image_checked=false;
  if(key==='stale')row.mapping_review.question_sha256='a'.repeat(64);
  if(key==='path')row.frame_path='../../../../outside.jpg';if(key==='time')row.start_seconds=-1;
  assert.equal(M.resolve(bank,[row],file).candidates.length,0,key);
 }
});
