(function(){
  'use strict';
  const M=window.AuthorNoteReview,DATA=JSON.parse(document.getElementById('dataset').textContent),$=id=>document.getElementById(id);
  const KEY='degree:pdr:author-note-review:20261121:v1';
  let state=M.fresh(DATA),currentId=DATA.records[0]?.id??null,filter='all';
  const labels={approved:'Погоджено',rejected:'Відхилено',unreviewed:'Очікує рішення'};
  function message(text){$('message').textContent=text;$('message').hidden=!text;}
  function save(){try{localStorage.setItem(KEY,JSON.stringify(M.envelope(DATA,state,currentId)));$('save').textContent='Збережено в браузері';}catch(e){$('save').textContent='Не вдалося зберегти. Експортуйте JSON.';message(e.message);}}
  try{const raw=localStorage.getItem(KEY);if(raw){const restored=M.validate(DATA,JSON.parse(raw));state=restored.state;currentId=restored.currentId??currentId;}}catch(e){message('Попередній запис не перезаписано: '+e.message);}
  function q(){return DATA.records.find(q=>q.id===currentId);}
  function visible(){return DATA.records.filter(q=>filter==='all'||state[String(q.id)].status===filter);}
  function para(parent,text){const p=document.createElement('p');p.textContent=text;parent.append(p);return p;}
  function fitText(){for(const id of ['note','comment']){const el=$(id);el.style.height='auto';el.style.height=el.scrollHeight+'px';}}
  function safe(url){try{const u=new URL(url);return u.protocol==='https:'&&!u.username&&!u.password?u.href:null;}catch{return null;}}
  function renderList(){
    const list=visible();if(!list.some(q=>q.id===currentId))currentId=list[0]?.id??null;
    $('question').replaceChildren();for(const item of list){const o=document.createElement('option');o.value=item.id;o.textContent=item.source_key+' · '+labels[state[String(item.id)].status];o.selected=item.id===currentId;$('question').append(o);}
    const n=M.stats(state);$('counts').textContent=`Погоджено ${n.approved} · Відхилено ${n.rejected} · Очікують ${n.unreviewed}`;
  }
  function render(){
    renderList();const item=q();$('card').hidden=!item;$('empty').hidden=!!item;if(!item)return;
    const row=state[String(item.id)];$('number').textContent='Запитання '+item.source_key;$('body').textContent=item.body;$('decision').textContent=labels[row.status];
    $('images').replaceChildren();for(const im of item.images){const a=document.createElement('a');a.href=im.path;a.target='_blank';a.rel='noopener';const img=document.createElement('img');img.src=im.path;img.alt='Оригінальна ілюстрація до '+item.source_key;img.loading='lazy';a.append(img);$('images').append(a);}
    $('options').replaceChildren();for(const o of item.options){const li=document.createElement('li');li.textContent=o.body;if(o.is_correct)li.className='correct';$('options').append(li);}
    $('answer').textContent='№'+item.official_answer.ordinal+' — '+item.official_answer.body;
    $('reference').textContent=item.reference;$('rule').textContent=item.current_rule;$('note').value=row.note_text;$('comment').value=row.reviewer_comment;
    fitText();
    $('sources').replaceChildren();for(const id of item.source_ids){const source=DATA.sources[id],url=safe(source.url),li=document.createElement('li');if(url){const a=document.createElement('a');a.href=url;a.textContent=source.title;a.target='_blank';a.rel='noopener noreferrer';li.append(a);}else li.textContent=source.title;if(source.local_path?.startsWith('../../../database/generated/')&&!source.local_path.includes('\\')){const local=document.createElement('a');local.href=source.local_path;local.target='_blank';local.rel='noopener';local.textContent='Збережений оригінал';const p=document.createElement('p');p.append(local);li.append(p);}$('sources').append(li);}
    $('proof').textContent='Перевірено '+DATA.created_at+'. Редакція банку: '+DATA.edition+'. SHA-256 запитання: '+item.question_sha256+'. Підстава: '+item.basis_sha256+'.';
    $('explanation').replaceChildren();for(const text of item.published_explanation.split(/\n\s*\n/).filter(Boolean))para($('explanation'),text);
    $('approve').disabled=!row.note_text.trim();const list=visible(),i=list.findIndex(q=>q.id===currentId);$('previous').disabled=i<=0;$('next').disabled=i<0||i>=list.length-1;
  }
  function move(delta){const list=visible(),i=list.findIndex(q=>q.id===currentId);if(list[i+delta]){currentId=list[i+delta].id;render();save();window.scrollTo({top:0,behavior:'instant'});}}
  $('question').onchange=()=>{currentId=Number($('question').value);render();save();};
  $('filter').onchange=()=>{filter=$('filter').value;render();};
  function edit(){const item=q();if(!item)return;try{M.edit(item,state,$('note').value,$('comment').value);fitText();if(filter!=='all'&&state[String(item.id)].status!==filter){filter='all';$('filter').value='all';}$('decision').textContent=labels[state[String(item.id)].status];$('approve').disabled=!$('note').value.trim();renderList();save();}catch(e){message(e.message);}}
  $('note').oninput=edit;$('comment').oninput=edit;
  for(const [id,status] of [['approve','approved'],['reject','rejected']])$(id).onclick=()=>{try{M.decide(q(),state,status);message('');render();save();}catch(e){message(e.message);}};
  $('previous').onclick=()=>move(-1);$('next').onclick=()=>move(1);
  $('export').onclick=()=>{try{const result=M.envelope(DATA,state,currentId),blob=new Blob([JSON.stringify(result,null,2)+'\n'],{type:'application/json'}),url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download='pdr-author-note-decisions-'+new Date().toISOString().replace(/:/g,'-')+'.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}catch(e){message(e.message);}};
  $('import').onclick=()=>$('file').click();
  $('file').onchange=async()=>{const file=$('file').files[0];if(!file)return;try{if(file.size>2e6)throw Error('Завеликий файл.');const checked=M.validate(DATA,JSON.parse(await file.text())),result=M.merge(DATA,state,checked.state);state=result.state;currentId=checked.currentId??currentId;render();save();message(result.conflicts.length?'Ваші локальні зміни збережено. Конфлікти: '+result.conflicts.join(', '):'Рішення імпортовано.');}catch(e){message('Імпорт відхилено без змін: '+e.message);}$('file').value='';};
  $('scope').textContent=DATA.confirmed+' примітки · '+DATA.scope+' перевірених запитань';$('excluded-heading').textContent='Не включено до погодження: '+DATA.excluded_count;
  for(const item of DATA.exclusions){const div=document.createElement('article');div.className='excluded-item';const heading=document.createElement('h3');heading.textContent=item.source_key+' · '+item.body;div.append(heading);para(div,'Збережена відповідь: №'+item.bank_ordinal);para(div,item.reason);$('excluded-list').append(div);}
  render();
  window.addEventListener('resize',()=>requestAnimationFrame(fitText));
})();
