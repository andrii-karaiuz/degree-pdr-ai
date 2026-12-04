// Verify the shared rendering model against every actual explanation exported
// by the read-only audit. This script never connects to PostgreSQL.
import fs from 'node:fs';
import assert from 'node:assert/strict';
import {fileURLToPath} from 'node:url';
import path from 'node:path';
import {groupExplanationRules,redundantIllustrationTitles} from '../../frontend/src/explanationGroups.ts';

const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'../..');
const folder=path.join(root,'database/generated/explanation-layout/20261121');
const records=JSON.parse(fs.readFileSync(path.join(folder,'runtime-explanations.json'),'utf8'));
let affected=0,fragments=0,groupCount=0,captionCount=0,artwork=0;
const examples=[];
for(const {source_key,payload} of records){
 const groups=groupExplanationRules(payload.rules);
 const rendered=groups.flatMap(g=>g.rules);
 const signature=r=>JSON.stringify([r.block_id,r.locator,r.body,r.application_text]);
 assert.deepEqual(new Set(rendered.map(signature)),new Set(payload.rules.map(signature)),source_key+' lost text');
 for(const group of groups){
  assert(group.rules.every(r=>r.section_number===group.section&&r.edition_date===group.editionDate));
  assert(group.rules.includes(group.anchor));
 }
 const blockIds=new Set(rendered.map(r=>r.block_id));
 const images=payload.illustrations||[];
 assert(images.every(image=>blockIds.has(image.block_id)),source_key+' image without its block');
 const hidden=redundantIllustrationTitles(images);
 const caption=t=>t.trim().replace(/\s+/g,' ');
 const meaningful=images.filter(i=>!/^Приклад застосування наведеного правила[.!]?$/iu.test(caption(i.title)));
 assert.deepEqual(new Set(meaningful.map(i=>caption(i.title))),new Set(images.filter(i=>!hidden.has(i.id)).map(i=>caption(i.title))));
 fragments+=payload.rules.length;groupCount+=groups.length;captionCount+=hidden.size;artwork+=images.length;
 if(groups.length<payload.rules.length){affected++;if(examples.length<12||source_key==='4:14')examples.push({source_key,quotes:payload.rules.length,groups:groups.length,images:images.length,has_note:!!payload.author_note});}
}
const report={passed:true,questions:records.length,affected_questions:affected,quotes_preserved:fragments,
 normative_groups:groupCount,illustrations_preserved:artwork,redundant_captions_suppressed:captionCount,
 notes_preserved:records.filter(r=>r.payload.author_note).length,examples};
fs.writeFileSync(path.join(folder,'corpus-check.json'),JSON.stringify(report,null,2)+'\n');
console.log(JSON.stringify(report));
