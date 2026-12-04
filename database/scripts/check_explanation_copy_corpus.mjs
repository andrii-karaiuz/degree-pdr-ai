import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import assert from 'node:assert/strict';
import {learnerCopy,sourceMetadata} from '../../frontend/src/explanationCopy.ts';
const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'../..');
const out=path.join(root,'database/generated/explanation-copy-cleanup/20261121');
const rows=JSON.parse(fs.readFileSync(path.join(out,'payloads.json'),'utf8'));
const report={passed:true,questions:rows.length,notes_audited:0,technical_titles_removed:0,technical_sections_removed:0,shortened:[],display:{}};
for(const r of rows){
 const p=r.payload,n=p.author_note?.text||'';
 if(n)report.notes_audited++;
 const texts=[...(p.external?[p.external.explanation_text]:[]),...p.rules.map(x=>x.application_text)];
 const clean=texts.map(t=>learnerCopy(t,n));
 if(p.external){
  const m=sourceMetadata(p.external.source_title,p.external.source_section);
  report.technical_titles_removed+=!!p.external.source_title&&!m.title;
  report.technical_sections_removed+=!!p.external.source_section&&!m.section;
 }
 if(texts.some((t,i)=>t!==clean[i]))report.shortened.push(r.source_key);
 assert.equal(p.author_note?.text,n||undefined);
 for(let i=0;i<texts.length;i++){
  if(!n)assert.equal(clean[i],texts[i].trim(),'Unexpected edit without approved note: '+r.source_key);
  if(texts[i].trim())assert(clean[i].trim()||n,'Lost text without note');
 }
 if(['33:149','12:4','54:14','53:29','55:20'].includes(r.source_key))report.display[r.source_key]={main:clean.filter(Boolean).join('\n\n'),note:n};
}
assert.equal(report.questions,2332);assert.equal(report.notes_audited,52);
assert(report.display['33:149'].main.includes('№1105 від 20.10.2023'));
assert(report.display['33:149'].main.includes('правильна відповідь — №4'));
assert(report.display['12:4'].main.includes('130 км/год'));
assert(report.display['12:4'].main.includes('стажем до двох років'));
fs.writeFileSync(path.join(out,'copy-audit.json'),JSON.stringify(report,null,2)+'\n');
console.log(JSON.stringify({...report,display:undefined}));
