(function(){
 'use strict';
 const M=window.ReviewModel,DATA=JSON.parse(document.getElementById('review-data').textContent);
 const $=id=>document.getElementById(id),byId=new Map(DATA.questions.map(q=>[q.id,q]));
 const labels={unreviewed:'Рішення ще не обрано',approved:'Погоджено вами',rework:'Потрібно переробити',pending:'Залишено на перевірку',expert:'Потребує експерта'};
 const storageKey='degree-pdr-offline-review:'+DATA.dataset_id;
 let state=M.blankState(DATA),currentId=state.last_question_id,storageAvailable=true,saveTimer=null,lastExported=null,pendingImport=null;
 let storageReadFailed=false;
 const baselineSignature=M.sha256(M.canonical(DATA.questions.map(q=>{const d=state.decisions[q.id];return [q.id,d.status,d.final_explanation,d.notes,d.personal_answer_ordinal??null,d.personal_rationale??'',d.personal_recorded_at??null];})));
 let filters={query:'',topic:'',issue:'',status:'all'};
 const now=()=>new Date().toISOString();
 function text(tag,content,className){const node=document.createElement(tag);node.textContent=content;if(className)node.className=className;return node;}
 function notify(message,error=false){$('message').textContent=message;$('message').classList.toggle('error',error);}
 function messageError(error){notify(error instanceof Error?error.message:String(error),true);}
 function modifiedSignature(){return M.sha256(M.canonical(DATA.questions.map(q=>{const d=state.decisions[q.id];return [q.id,d.status,d.final_explanation,d.notes,d.personal_answer_ordinal??null,d.personal_rationale??'',d.personal_recorded_at??null];})));}
 function save(){clearTimeout(saveTimer);saveTimer=null;if(storageReadFailed){$('storageStatus').textContent='Попередню пошкоджену чернетку не перезаписано. Збережіть поточну роботу у JSON або імпортуйте справну копію.';return;}try{localStorage.setItem(storageKey,JSON.stringify(M.exportEnvelope(DATA,state)));storageAvailable=true;$('storageStatus').textContent='Чернетку збережено у цьому браузері · '+new Date().toLocaleTimeString('uk-UA',{hour:'2-digit',minute:'2-digit'});$('storageStatus').classList.remove('error');}catch{storageAvailable=false;$('storageStatus').textContent='Сховище браузера недоступне. Збережіть роботу кнопкою «Завантажити JSON».';$('storageStatus').classList.add('error');}updateReminder();}
 function scheduleSave(){clearTimeout(saveTimer);saveTimer=setTimeout(save,250);$('storageStatus').textContent='Зберігаємо чернетку…';updateReminder();}
 function updateReminder(){const unsaved=modifiedSignature()!==lastExported;$('fileReminder').textContent=unsaved?'Є зміни, для яких ще не збережено копію у файлі JSON.':'Копію поточних текстів і рішень збережено у файл. Автозбереження діє окремо.';}
 try{let stored=localStorage.getItem(storageKey);if(!stored){for(const id of DATA.compatibility?.previous_dataset_ids||[]){stored=localStorage.getItem('degree-pdr-offline-review:'+id);if(stored)break;}}if(stored){state=M.importEnvelope(DATA,JSON.parse(stored));currentId=state.last_question_id;}}catch{storageAvailable=false;$('storageStatus').textContent='Не вдалося відновити локальну чернетку. Вона не перезаписана. Імпортуйте свою копію JSON.';$('storageStatus').classList.add('error');}
 if(!storageAvailable)storageReadFailed=true;
 function selected(){return byId.get(currentId);}
 function decision(){return state.decisions[currentId];}
 function visible(){return M.filter(DATA,state,filters);}
 function renderStats(){const s=M.stats(DATA,state);$('progressCount').textContent=s.decided+' / '+s.total;$('progressText').textContent='Рішень збережено · відкрито '+s.viewed+' запитань';$('progress').max=s.total;$('progress').value=s.decided;$('decisionCounts').replaceChildren(text('span','Погоджено: '+s.approved),text('span','На переробку: '+s.rework),text('span','На перевірці: '+(s.pending+s.expert)));}
 function renderList(){const list=visible(),select=$('questionSelect');select.replaceChildren();for(const q of list){const d=state.decisions[q.id],status=d.status==='approved'?'✓':d.status==='rework'?'↻':d.status==='expert'?'!':d.status==='pending'?'…':'';const option=text('option',(q.risk?'⚑ ':'')+q.source_key+' '+status+(q.discussed?' · обговорено':''));option.value=String(q.id);option.selected=q.id===currentId;select.append(option);}if(!list.some(q=>q.id===currentId))select.selectedIndex=-1;$('filterCount').textContent='Знайдено '+list.length+' із '+DATA.questions.length;$('position').textContent=list.some(q=>q.id===currentId)?(list.findIndex(q=>q.id===currentId)+1)+' / '+list.length:'Поточна картка поза фільтром';$('previous').disabled=!list.length||list[0]?.id===currentId;$('next').disabled=!list.length||list[list.length-1]?.id===currentId;}
 function badge(content,kind=''){return text('span',content,'badge '+kind);}
 function sourceTitle(source){return source.label||source.source_title||'Джерело не знайдено';}
 function safeLink(value){try{const url=new URL(value);return url.protocol==='https:'&&!url.username&&!url.password?url.href:null;}catch{return null;}}
 function renderSources(q){const holder=$('sources');holder.replaceChildren();if(!q.sources.length){holder.append(text('p','Надійного джерела для конкретного твердження не знайдено. Ключ банку сам по собі не є обґрунтуванням.','muted'));return;}
  for(const source of q.sources){const item=text('article','','source');item.append(text('h3',sourceTitle(source)));if(source.source_section)item.append(text('p',source.source_section,'muted'));item.append(text('p',source.kind==='pdr_rule'?'Офіційний нормативний текст · редакція '+DATA.edition:'Джерело для редакторської перевірки. Незалежного експертного підтвердження цей пакет не засвідчує.','muted'));if(source.body)item.append(text('p',source.body,'prose'));if(source.support_note)item.append(text('p',source.support_note,'prose'));const url=safeLink(source.source_url);if(url){const a=text('a','Відкрити першоджерело');a.href=url;a.target='_blank';a.rel='noopener noreferrer';item.append(a);}if(source.block_id){const details=document.createElement('details');details.append(text('summary','Точна прив’язка джерела'));details.append(text('p','Блок '+source.block_id+' · '+source.locator+' · редакція '+DATA.edition,'muted'));item.append(details);}holder.append(item);}
 }
 function renderQuestion(focus=false){const q=selected();if(!q)return;const d=decision();state.last_question_id=q.id;if(!d.viewed_at){d.viewed_at=now();scheduleSave();}const tags=$('badges');tags.replaceChildren();if(q.risk&&!q.editorial_approval_enabled)tags.append(badge('Ризиковий випадок','risk'));if(q.discussed)tags.append(badge('Раніше обговорено'));if(!q.editorial_approval_enabled)tags.append(badge(q.queue_label));if(q.needs_expert&&!q.editorial_approval_enabled)tags.append(badge('Потрібна фахова перевірка','draft'));
  $('questionTitle').textContent='Запитання № '+q.source_key;$('topicTitle').textContent='Тема '+q.topic.code+' · '+q.topic.title;$('questionText').textContent=q.body;
  $('discussed').hidden=!q.discussed;$('discussed').textContent=q.discussion_note||'';
  const images=$('images');images.replaceChildren();if(!q.images.length)images.append(text('p','У цього запитання немає зображення в наявному банку.','muted'));for(const img of q.images){
   const button=text('button','','image-button');button.type='button';button.setAttribute('aria-label','Збільшити ілюстрацію до запитання '+q.source_key);
   const image=document.createElement('img');image.alt='Ілюстрація до запитання '+q.source_key;image.loading='lazy';
   const caption=text('span','Натисніть, щоб збільшити зображення','image-caption');let attemptedFallback=false,missing=false,actualPath=img.path;
   image.addEventListener('error',()=>{
    if(!attemptedFallback&&img.fallback){attemptedFallback=true;actualPath=img.fallback;image.src=actualPath;return;}
    missing=true;button.disabled=true;button.replaceChildren(text('span','Оригінальне зображення не знайдено в цьому комплекті. Перемістіть папку teacher/images у review-ui/images або відкрийте сторінку всередині початкового проєкту.','missing-image'));
   });
   image.src=img.path;
   button.append(image,caption);
   button.addEventListener('click',()=>{if(!missing)openImage({...img,path:actualPath},q);});images.append(button);
  }
  const options=$('options');options.replaceChildren();for(const option of q.options){const row=text('li','','option'+(option.is_correct?' correct':''));row.dataset.ordinal=String(option.ordinal);row.dataset.correct=String(option.is_correct);const body=text('div',option.body);if(option.is_correct)body.append(text('span','✓ Правильна відповідь','correct-label'));row.append(text('span',String(option.ordinal),'option-number'),body);options.append(row);}
  $('currentText').textContent=q.current.text||'Текст пояснення в базі відсутній. Нормативні цитати нижче не видаються за готове пояснення.';$('currentStatus').textContent=q.current.text?(q.current.published?'Опубліковано':'Не опубліковано'):'Тексту немає';$('currentStatus').className='badge '+(q.current.published?'approved':'draft');
  $('proposalText').textContent=q.proposal.text||'';$('proposalSection').hidden=!q.proposal.text;$('unresolvedCase').hidden=!!q.proposal.text;$('proposalHeading').textContent=!M.canApprove(q)?'Навчальний розбір · погодження заблоковано':'Готове запропоноване пояснення';$('proposalNote').textContent=!M.canApprove(q)?'Є невирішене питання щодо обґрунтування. Причину наведено в деталях перевірки.':'';$('savedAnswer').textContent=q.options.filter(o=>o.is_correct).map(o=>'№'+o.ordinal+' — '+o.body).join('; ');$('editorialNotes').textContent=q.editorial_notes||q.proposal.note||'';$('useProposal').disabled=!q.proposal.text;
  $('reason').textContent=q.reason;$('issueBadges').replaceChildren(...q.issues.map(issue=>badge(DATA.issue_labels[issue]||issue)));$('riskDetail').hidden=!q.risk;$('riskDetail').textContent=q.risk?.detail||'';renderSources(q);
  if(q.editorial_approval_enabled){
   $('proposalNote').textContent='';
   const prior=q.previous_editor_decision;
   if(prior&&prior.final_explanation!==q.proposal.text){
    const history=document.createElement('details');history.append(text('summary','Попередній текст і рішення'));
    history.append(text('p',labels[prior.status]+' · '+(prior.updated_at||'без ручної зміни'),'muted'));
    history.append(text('p',prior.final_explanation,'prose'));
    if(prior.notes)history.append(text('p',prior.notes,'prose'));
    $('sources').append(history);
   }
  }
  $('finalText').value=d.final_explanation;$('notes').value=d.notes;renderDecision();renderStats();renderList();$('card').hidden=false;$('empty').hidden=true;if(focus){$('questionTitle').focus({preventScroll:true});$('main').scrollIntoView({block:'start',behavior:'auto'});}
  if($('publicationConflict')){$('publicationConflict').hidden=!q.approval_blocked;$('publicationConflictText').textContent=q.publication_conflict_text||q.editorial_notes||q.reason;}
  if($('personalSection')){
   $('personalSection').hidden=!q.approval_blocked;
   const select=$('personalAnswer');select.replaceChildren();const empty=text('option','Оберіть варіант');empty.value='';select.append(empty);
   for(const o of q.options){const option=text('option','№'+o.ordinal+' — '+o.body);option.value=String(o.ordinal);select.append(option);}
   select.value=d.personal_answer_ordinal===null?'':String(d.personal_answer_ordinal);$('personalRationale').value=d.personal_rationale||'';
   $('personalStatus').textContent=d.personal_recorded_at?'Особисту позицію збережено. Блокування публікації залишається чинним.':'';
  }
 }
 function renderDecision(){const d=decision();$('approve').disabled=!M.canApprove(selected());$('approve').title=M.canApprove(selected())?'':'Погодження заблоковано: спочатку потрібне повне пояснення та вирішення конфліктів.';$('decisionStatus').textContent=labels[d.status]+(d.updated_at?' · '+new Date(d.updated_at).toLocaleString('uk-UA'):'');for(const [id,status]of [['approve','approved'],['rework','rework'],['pending','pending'],['expert','expert']]){$(id).setAttribute('aria-pressed',String(d.status===status));}}
 function edit(field,value){const d=decision();d[field]=value;d.updated_at=now();if(d.status==='approved')d.status='pending';renderDecision();renderStats();renderList();scheduleSave();}
 function choose(status){if(status==='approved'&&!M.canApprove(selected())){notify('Погодження заблоковано до вирішення зауважень у деталях перевірки.',true);return;}const d=decision();if(status==='approved'&&!d.final_explanation.trim()){notify('Спочатку напишіть остаточне пояснення. Порожній текст не можна погодити.',true);$('finalText').focus();return;}d.status=status;d.updated_at=now();d.viewed_at=d.viewed_at||now();renderDecision();renderStats();renderList();save();notify(status==='approved'?'Редакторське погодження збережено. Експортуйте JSON для перенесення остаточного тексту в застосунок.':'Рішення збережено: '+labels[status].toLocaleLowerCase('uk')+'.');}
 function navigate(id){if(!byId.has(id))return;save();currentId=id;state.last_question_id=id;renderQuestion(true);save();}
 function applyFilters(){filters={query:$('search').value,topic:$('topic').value,issue:$('issue').value,status:$('status').value};const list=visible();if(!list.length){$('card').hidden=true;$('empty').hidden=false;renderList();return;}if(!list.some(q=>q.id===currentId))currentId=list[0].id;renderQuestion();}
 function clearFilters(){for(const id of ['search','topic','issue'])$(id).value='';$('status').value='all';filters={query:'',topic:'',issue:'',status:'all'};renderQuestion();}
 function fileName(extension){return 'pdr-review-decisions-'+new Date().toISOString().replace(/[:.]/g,'-')+'.'+extension;}
 function download(content,type,name){const url=URL.createObjectURL(new Blob([content],{type})),a=document.createElement('a');a.href=url;a.download=name;document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),30000);}
 function exported(){lastExported=modifiedSignature();updateReminder();notify('Файл рішень підготовлено. Перевірте, що він збережений у вашій папці завантажень.');}
 function exportJSON(){save();download(JSON.stringify(M.exportEnvelope(DATA,state),null,2),'application/json;charset=utf-8',fileName('json'));exported();}
 $('exportJSON').addEventListener('click',exportJSON);
 $('saveJSON').addEventListener('click',async()=>{if(typeof window.showSaveFilePicker!=='function'){exportJSON();return;}try{save();const handle=await window.showSaveFilePicker({suggestedName:fileName('json'),types:[{description:'Рішення перевірки ПДР',accept:{'application/json':['.json']}}]});const writer=await handle.createWritable();await writer.write(JSON.stringify(M.exportEnvelope(DATA,state),null,2));await writer.close();exported();}catch(error){if(error.name!=='AbortError')messageError(error);}});
 $('exportCSV').addEventListener('click',()=>{save();download(M.exportCSV(DATA,state),'text/csv;charset=utf-8',fileName('csv'));notify('CSV підготовлено. Для продовження роботи на іншому комп’ютері також збережіть JSON.');});
 $('importJSON').addEventListener('click',()=>$('importFile').click());
 $('importFile').addEventListener('change',async event=>{const file=event.target.files[0];event.target.value='';if(!file)return;try{if(file.size>30*1024*1024)throw Error('Файл завеликий: максимальний розмір 30 МБ.');const incoming=M.importEnvelope(DATA,JSON.parse(await file.text()));const preview=M.merge(DATA,state,incoming);pendingImport=incoming;$('importSummary').textContent='Файл перевірено: '+DATA.questions.length+' запитань. Імпортується '+preview.applied+' змінених рішень. Розбіжностей із вашими правками: '+preview.conflicts+'.';$('importDialog').showModal();}catch(error){pendingImport=null;messageError(error);}});
 function applyImport(preferIncoming){if(!pendingImport)return;const merged=M.merge(DATA,state,pendingImport,preferIncoming);state=merged.state;currentId=state.last_question_id;pendingImport=null;storageReadFailed=false;$('importDialog').close();clearFilters();save();notify('Імпортовано '+merged.applied+' рішень. '+(merged.conflicts&&!preferIncoming?'Ваші правки у '+merged.conflicts+' розбіжностях збережено.':''));}
 $('mergeImport').addEventListener('click',()=>applyImport(false));$('replaceImport').addEventListener('click',()=>applyImport(true));$('cancelImport').addEventListener('click',()=>{pendingImport=null;$('importDialog').close();});
 for(const q of DATA.topics){const option=text('option',q.code+' · '+q.title);option.value=q.code;$('topic').append(option);}for(const [id,label]of Object.entries(DATA.issue_labels)){if(!DATA.questions.some(q=>q.issues.includes(id)))continue;const option=text('option',label);option.value=id;$('issue').append(option);}
 for(const id of ['search','topic','issue','status'])$(id).addEventListener(id==='search'?'input':'change',applyFilters);
 $('clearFilters').addEventListener('click',clearFilters);$('emptyReset').addEventListener('click',clearFilters);$('questionSelect').addEventListener('change',e=>navigate(Number(e.target.value)));
 $('previous').addEventListener('click',()=>{const list=visible(),index=list.findIndex(q=>q.id===currentId);if(index>0)navigate(list[index-1].id);else if(index<0&&list.length)navigate(list[0].id);});
 $('next').addEventListener('click',()=>{const list=visible(),index=list.findIndex(q=>q.id===currentId);if(index<list.length-1)navigate(list[index+1].id);});
 $('finalText').addEventListener('input',e=>edit('final_explanation',e.target.value));$('notes').addEventListener('input',e=>edit('notes',e.target.value));
 $('useProposal').addEventListener('click',()=>{if(decision().final_explanation!==M.initialText(selected())&&decision().final_explanation.trim()&&!window.confirm('Замінити ваш поточний текст запропонованою чернеткою? Ваші зауваження залишаться.'))return;edit('final_explanation',selected().proposal.text);$('finalText').value=decision().final_explanation;notify('Пропозицію скопійовано лише у ваше редаговане поле.');});
 for(const [id,status]of [['approve','approved'],['rework','rework'],['pending','pending'],['expert','expert']])$(id).addEventListener('click',()=>choose(status));
 if($('recordPersonal'))$('recordPersonal').addEventListener('click',()=>{
  const q=selected(),ordinal=Number($('personalAnswer').value),rationale=$('personalRationale').value.trim();
  if(!q.options.some(o=>o.ordinal===ordinal)||rationale.length<25){notify('Оберіть варіант і наведіть обґрунтування від 25 символів. Особисте рішення не знімає блокування публікації.',true);return;}
  const d=decision();d.personal_answer_ordinal=ordinal;d.personal_rationale=rationale;d.personal_recorded_at=now();d.updated_at=now();
  if(d.status==='unreviewed')d.status='expert';renderDecision();renderStats();renderList();save();
  $('personalStatus').textContent='Особисту позицію збережено. Блокування публікації залишається чинним.';
  notify('Особисте рішення з обґрунтуванням збережено локально. Правильний ключ і блокування публікації не змінено.');
 });
 $('edition').textContent=DATA.edition;$('historyNote').textContent=DATA.history.available?'історію шести питань враховано':'шість раніше обговорених питань позначено';
 // Full-size viewing with aspect-preserving zoom and pointer panning.
 let zoom=100,fit={width:0,height:0},drag=null;
 function sizeImage(reset=false){const image=$('largeImage'),viewport=$('imageViewport');if(!image.naturalWidth)return;const ratio=Math.min((viewport.clientWidth-24)/image.naturalWidth,(viewport.clientHeight-24)/image.naturalHeight,1);fit={width:image.naturalWidth*Math.max(.01,ratio),height:image.naturalHeight*Math.max(.01,ratio)};drawZoom(reset);}
 function drawZoom(reset=false){const viewport=$('imageViewport'),image=$('largeImage'),stage=$('imageStage'),width=fit.width*zoom/100,height=fit.height*zoom/100;const oldW=Number(image.dataset.width)||width,oldH=Number(image.dataset.height)||height;const x=(viewport.scrollLeft+viewport.clientWidth/2)/Math.max(oldW,1),y=(viewport.scrollTop+viewport.clientHeight/2)/Math.max(oldH,1);const stageW=Math.max(viewport.clientWidth,width+24),stageH=Math.max(viewport.clientHeight,height+24);stage.style.width=stageW+'px';stage.style.height=stageH+'px';image.style.width=width+'px';image.style.height=height+'px';image.style.left=(stageW-width)/2+'px';image.style.top=(stageH-height)/2+'px';image.dataset.width=String(width);image.dataset.height=String(height);$('zoom').value=String(zoom);$('zoomLabel').textContent=zoom+'%';$('zoomOut').disabled=zoom===100;$('zoomIn').disabled=zoom===400;if(reset){viewport.scrollLeft=0;viewport.scrollTop=0;}else{viewport.scrollLeft=x*width-viewport.clientWidth/2;viewport.scrollTop=y*height-viewport.clientHeight/2;}}
 function setZoom(value){zoom=Math.max(100,Math.min(400,value));drawZoom();}
 function openImage(img,q){zoom=100;$('imageTitle').textContent='Запитання '+q.source_key;$('largeImage').alt='Ілюстрація до запитання '+q.source_key;$('largeImage').onload=()=>sizeImage(true);$('largeImage').src=img.path;$('imageDialog').showModal();if($('largeImage').complete)sizeImage(true);}
 async function closeImage(){if(document.fullscreenElement)await document.exitFullscreen().catch(()=>{});$('imageDialog').close();}
 $('closeImage').addEventListener('click',()=>void closeImage());$('imageDialog').addEventListener('cancel',()=>{if(document.fullscreenElement)void document.exitFullscreen();});
 $('zoom').addEventListener('input',e=>setZoom(Number(e.target.value)));$('zoomIn').addEventListener('click',()=>setZoom(zoom+25));$('zoomOut').addEventListener('click',()=>setZoom(zoom-25));
 $('fullscreen').addEventListener('click',async()=>{try{if(document.fullscreenElement)await document.exitFullscreen();else if(document.documentElement.requestFullscreen)await document.documentElement.requestFullscreen();else notify('Браузер не підтримує системний повноекранний режим. Ілюстрацію відкрито у великому вікні.');}catch{notify('Повноекранний режим недоступний у цьому браузері. Велике вікно і масштабування працюють.');}});
 const viewport=$('imageViewport');viewport.addEventListener('pointerdown',event=>{if(zoom===100||event.button!==0)return;drag={x:event.clientX,y:event.clientY,left:viewport.scrollLeft,top:viewport.scrollTop};viewport.classList.add('dragging');viewport.setPointerCapture(event.pointerId);event.preventDefault();});viewport.addEventListener('pointermove',event=>{if(!drag)return;viewport.scrollLeft=drag.left+drag.x-event.clientX;viewport.scrollTop=drag.top+drag.y-event.clientY;});const endDrag=()=>{drag=null;viewport.classList.remove('dragging');};viewport.addEventListener('pointerup',endDrag);viewport.addEventListener('pointercancel',endDrag);viewport.addEventListener('wheel',event=>{if(!event.ctrlKey)return;event.preventDefault();setZoom(zoom+(event.deltaY<0?25:-25));},{passive:false});
 new ResizeObserver(()=>{if($('imageDialog').open)sizeImage();}).observe(viewport);
 window.addEventListener('pagehide',save);window.addEventListener('beforeunload',event=>{if(saveTimer)save();const sig=modifiedSignature();if(sig!==lastExported&&sig!==baselineSignature){event.preventDefault();event.returnValue='';}});
 renderQuestion();if(storageAvailable)save();updateReminder();
 // Read-only diagnostics expose the same in-memory format for offline QA.
 window.PDRReview={dataset:DATA,getState:()=>structuredClone(state),export:()=>M.exportEnvelope(DATA,state),integrity:()=>M.importEnvelope(DATA,M.exportEnvelope(DATA,state))};
})();
