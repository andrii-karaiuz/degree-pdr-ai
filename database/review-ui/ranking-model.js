/* Offline editorial decisions. Uses the existing review SHA-256 implementation. */
(function(root,factory){const dep=typeof module==='object'&&module.exports?require('./model.js'):root.ReviewModel;
 const api=factory(dep);if(typeof module==='object'&&module.exports)module.exports=api;else root.RankingReview=api;
})(typeof globalThis==='object'?globalThis:this,function(H){
 'use strict';
 const FORMAT='pdr-ranking-editorial/1',DECISIONS=['unreviewed','main','author','rejected'],AUTHOR_LIMIT=100;
 const localScreenshot=path=>typeof path==='string'&&/^\.\.\/\.\.\/generated\/ranking-screens\/\d{8}\/source\/IMG_[A-Za-z0-9_ ()-]+\.(jpg|png)$/i.test(path);
 const localVideoFrame=path=>typeof path==='string'&&/^\.\.\/\.\.\/generated\/hardest-questions\/[A-Za-z0-9_-]{11}\/frames\/frame-\d{5}\.jpg$/.test(path);
 function videoProof(source,q){const p=source?.mapping_review;return /^[A-Za-z0-9_-]{11}$/.test(source?.youtube_id||'')&&localVideoFrame(source.frame_path)&&source.frame_path.includes('/'+source.youtube_id+'/frames/')&&/^[a-f0-9]{64}$/.test(source.frame_sha256||'')&&Number.isFinite(source.start_seconds)&&source.start_seconds>=0&&p?.status==='verified'&&p.method==='frame_text_and_bank_image_review'&&p.question_sha256===q.question_sha256&&p.question_text_checked===true&&p.bank_record_checked===true&&p.image_checked===true&&p.independent_expert_review===false;}
 function screenshotProof(source,q){const p=source?.mapping_review;return localScreenshot(source?.screenshot_path)&&/^[a-f0-9]{64}$/.test(source.screenshot_sha256||'')&&/^[a-f0-9]{64}$/.test(source.archive_sha256||'')&&p?.status==='verified'&&['text_options_and_visual_image_review','bank_text_and_full_record_with_visual_source'].includes(p.method)&&p.question_sha256===q.question_sha256&&p.question_text_checked===true&&p.all_options_checked===true&&(p.bank_record_checked===true||p.method==='text_options_and_visual_image_review')&&p.image_checked===true&&p.independent_expert_review===false;}
 const clean=s=>String(s??'').normalize('NFC').replace(/\s+/g,' ').trim();
 function key(s){const v=clean(s);return v.replace(/^(\d+(?:\.\d+)?)\s*[.:\s]\s*(\d+)$/,'$1:$2');}
 function blank(){return {candidates:[],issues:[],excluded:[],file:null,decisions:{},current:0};}
 function resolve(bank,rows,file){
  const state=blank();state.file=file;const seen=new Map();
  rows.forEach((raw,index)=>{
   const r=typeof raw==='string'?{source_key:raw}:raw;
   if(!r||typeof r!=='object'){state.issues.push({index:index+1,reason:'Неповний запис',raw});return;}
   if(r.mapping_status==='needs_review'){state.issues.push({index:index+1,reason:clean(r.reason)||'Відповідність потребує уточнення',raw:r});return;}
   const id=r.question_id??r.id,code=r.source_key??r.number;
   let matches=[],method='explicit_identifier';
   if(id!==undefined||code!==undefined){
    matches=bank.questions.filter(q=>(id===undefined||q.id===Number(id))&&(code===undefined||q.source_key===key(code)));
   }else if(r.body&&Array.isArray(r.options)){
    method='exact_text_and_options';
    matches=bank.questions.filter(q=>clean(q.body)===clean(r.body)&&q.options.length===r.options.length&&q.options.every((o,i)=>clean(o.body)===clean(r.options[i]?.body??r.options[i])));
    if(matches.some(q=>q.images.length)&&!Array.isArray(r.images)){state.issues.push({index:index+1,reason:'Для зіставлення за текстом потрібна перевірка ілюстрації',raw:r});return;}
   }
   const q=matches.length===1?matches[0]:null;
   if(!q){state.issues.push({index:index+1,reason:matches.length?'Неоднозначна відповідність':'Немає точної відповідності ID/номера або повного тексту й варіантів',raw:r});return;}
   if(r.mapping_method==='reviewed_screenshot'){
    if(!screenshotProof(r,q)){state.issues.push({index:index+1,reason:'Неповна перевірка відповідності скриншота',raw:r});return;}
    method='reviewed_screenshot';
   }
   if(r.mapping_method==='reviewed_video_frame'){
    if(!videoProof(r,q)){state.issues.push({index:index+1,reason:'Немає перевіреного зіставлення кадру з банком',raw:r});return;}
    method='reviewed_video_frame';
   }
   if(r.body&&clean(r.body)!==clean(q.body)||Array.isArray(r.options)&&(q.options.length!==r.options.length||!q.options.every((o,i)=>clean(o.body)===clean(r.options[i]?.body??r.options[i])))){
    state.issues.push({index:index+1,reason:'Номер знайдено, але текст або варіанти відрізняються',raw:r});return;
   }
   if(Array.isArray(r.images)&&(q.images.length!==r.images.length||!q.images.every((im,i)=>im.sha256===(r.images[i]?.sha256??r.images[i])))){
    state.issues.push({index:index+1,reason:'Ілюстрації не підтверджені контрольними сумами',raw:r});return;
   }
   if(q.existing_main){state.excluded.push({source_key:q.source_key,index:index+1,reason:'Уже в основному списку'});return;}
   const source={file:file.name,file_sha256:file.sha256,row:index+1,description:clean(r.source??r.source_url??'Файл кандидатів'),source_position:r.source_position??null};
   if(method==='reviewed_screenshot')for(const field of ['screenshot_path','screenshot_sha256','archive_sha256','mapping_review'])source[field]=r[field];
   if(method==='reviewed_video_frame')for(const field of ['youtube_id','video_title','start_seconds','video_position','frame_path','frame_sha256','mapping_review'])source[field]=r[field];
   if(seen.has(q.id)){seen.get(q.id).sources.push(source);return;}
   const candidate={id:String(q.id),question_id:q.id,source_key:q.source_key,question_sha256:q.question_sha256,mapping_method:method,sources:[source],...(r.alternative_group?{alternative_group:r.alternative_group,alternative_index:r.alternative_index,alternative_keys:r.alternative_keys}: {})};
   seen.set(q.id,candidate);state.candidates.push(candidate);state.decisions[candidate.id]={decision:'unreviewed',updated_at:null};
  });return state;
 }
 function retainDecisions(bank,previous,incoming){
  // Re-reading the same/updated candidate file must not erase explicit choices.
  // Only identical question snapshots can inherit a saved editorial decision.
  for(const q of incoming.candidates){const old=previous.candidates.find(p=>p.question_id===q.question_id&&p.question_sha256===q.question_sha256);
   if(old&&previous.decisions[old.id]?.decision!=='unreviewed')incoming.decisions[q.id]={...previous.decisions[old.id]};}
  if(stats(incoming).main>bank.required_main)throw Error('Збережені рішення перевищують кількість основних місць. Імпортуйте попередню редакцію для уточнення.');
  return incoming;
 }
 function stats(state){const counts={main:0,author:0,rejected:0,unreviewed:0};state.candidates.forEach(q=>counts[state.decisions[q.id]?.decision||'unreviewed']++);return counts;}
 function decide(bank,state,id,decision,now=new Date().toISOString()){
  if(!state.candidates.some(q=>q.id===id)||!DECISIONS.includes(decision))throw Error('Невідоме рішення або кандидат.');
  if(decision==='main'&&state.decisions[id]?.decision!=='main'&&stats(state).main>=bank.required_main)throw Error('Усі місця основного списку вже заповнені.');
  if(decision==='author'&&state.decisions[id]?.decision!=='author'&&stats(state).author>=AUTHOR_LIMIT)throw Error('Добірка автошколи вже містить 100 запитань.');
  const selected=state.candidates.find(q=>q.id===id);
  if(['main','author'].includes(decision)&&selected?.alternative_group&&state.candidates.some(q=>q.id!==id&&q.alternative_group===selected.alternative_group&&['main','author'].includes(state.decisions[q.id]?.decision)))throw Error('Для однієї позиції джерела можна обрати лише один відповідник.');
  state.decisions[id]={decision,updated_at:decision==='unreviewed'?null:now};return state;
 }
 function envelope(bank,state,mode='draft',now=new Date().toISOString()){
  if(mode==='approved'&&(stats(state).main!==bank.required_main||!state.file))throw Error('Спочатку заповніть усі місця основного списку.');
  if(mode==='approved'&&stats(state).author>AUTHOR_LIMIT)throw Error('Збережені рішення містять понад 100 запитань автошколи. Уточніть відбір; попередні рішення не видалено.');
  const candidates=state.candidates.filter(q=>mode!=='approved'||['main','author'].includes(state.decisions[q.id]?.decision));
  const payload={mode,bank_manifest_id:bank.manifest_id,baseline_main_sha256:bank.baseline_main_sha256,required_main:bank.required_main,
   candidate_file:state.file,candidates,decisions:candidates.map(q=>({candidate_id:q.id,...state.decisions[q.id]})),
   issues:mode==='draft'?state.issues:[],excluded:mode==='draft'?state.excluded:[],exported_at:now};
  return {format:FORMAT,payload,sha256:H.sha256(H.canonical(payload))};
 }
 function validate(bank,value){
  if(value?.format!==FORMAT||value.sha256!==H.sha256(H.canonical(value.payload)))throw Error('Некоректний формат або контрольна сума JSON.');
  const p=value.payload;
  if(p.bank_manifest_id!==bank.manifest_id||p.baseline_main_sha256!==bank.baseline_main_sha256||p.required_main!==bank.required_main)throw Error('Файл належить іншій редакції банку або початковому списку.');
  if(!['draft','approved'].includes(p.mode)||!Array.isArray(p.candidates)||!Array.isArray(p.decisions)||p.candidates.length!==p.decisions.length)throw Error('Некоректний список рішень.');
  const state=blank();state.file=p.candidate_file;state.issues=p.issues||[];state.excluded=p.excluded||[];const ids=new Set();
  for(const r of p.candidates){
   const q=bank.questions.find(q=>q.id===r.question_id),d=p.decisions.find(d=>d.candidate_id===r.id);
   if(!q||q.existing_main||ids.has(q.id)||r.id!==String(q.id)||r.source_key!==q.source_key||r.question_sha256!==q.question_sha256||!['explicit_identifier','exact_text_and_options','reviewed_screenshot','reviewed_video_frame'].includes(r.mapping_method)||!Array.isArray(r.sources)||!r.sources.length)throw Error('Невідомий, повторний або змінений кандидат.');
   if(['reviewed_screenshot','reviewed_video_frame'].includes(r.mapping_method)&&!r.sources.every(s=>screenshotProof(s,q)||videoProof(s,q)))throw Error('Змінена або неповна перевірка кадру чи скриншота.');
   if(!d||!DECISIONS.includes(d.decision)||p.decisions.filter(x=>x.candidate_id===r.id).length!==1||d.decision!=='unreviewed'&&!Number.isFinite(Date.parse(d.updated_at)))throw Error('Некоректне рішення або дата.');
   if(p.mode==='approved'&&!['main','author'].includes(d.decision))throw Error('Погоджений файл містить непогоджені записи.');
   ids.add(q.id);state.candidates.push(r);state.decisions[r.id]={decision:d.decision,updated_at:d.updated_at};
  }
  if(stats(state).main>bank.required_main||p.mode==='approved'&&stats(state).main!==bank.required_main)throw Error('Неправильна кількість основних запитань.');
  if(p.mode==='approved'&&stats(state).author>AUTHOR_LIMIT)throw Error('Добірка автошколи перевищує 100 запитань.');
  return state;
 }
 function parse(text,name){
  if(/\.json$/i.test(name)){const v=JSON.parse(text);const rows=Array.isArray(v)?v:(v.candidates??v.questions??v.records??v.items);if(!Array.isArray(rows))throw Error('JSON має містити масив кандидатів.');return rows;}
  const rows=text.replace(/^\ufeff/,'').split(/\r?\n/).map(s=>s.trim()).filter(Boolean);
  // Plain files deliberately require explicit identifiers, one per line.
  // Unknown lines remain issues; prose/numbers are never guessed as IDs.
  return rows.filter((s,i)=>!(i===0&&/^(source_key|number|номер)$/i.test(s))).map(s=>({source_key:s}));
 }
 return {FORMAT,DECISIONS,AUTHOR_LIMIT,key,blank,resolve,retainDecisions,stats,decide,envelope,validate,parse,localScreenshot,screenshotProof,localVideoFrame,videoProof};
});
