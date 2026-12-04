import {describe,expect,it} from 'vitest';
import {groupExplanationRules,redundantIllustrationTitles} from '../explanationGroups';
import type {ExplanationRule,ExplanationIllustration} from '../explanationGroups';

const parent:ExplanationRule={block_id:1,point_code:'4.16',body:'4.16. Synthetic parent:',
  section_number:4,locator:'parent',application_text:'Synthetic explanation.',edition_date:'2026-10-14'};
const child:ExplanationRule={...parent,block_id:2,locator:'child',body:'а) Synthetic unique subpoint.',application_text:''};
const image:ExplanationIllustration={id:10,block_id:1,point_code:'4.16',title:'Specific scene',
  status:'approved',url:'/api/theory/illustrations/10',source_url:'https://example.org/image.jpg',
  copyright_holder:'Synthetic author',usage_permission:'Synthetic permission',permission_url:null};

describe('Exact normative explanation groups',()=>{
 it('groups a numbered parent and inherited lettered fragments without losing any text',()=>{
  const groups=groupExplanationRules([parent,child]);
  expect(groups).toHaveLength(1);expect(groups[0].pointCode).toBe('4.16');
  expect(groups[0].rules).toEqual([parent,child]);expect(groups[0].anchor.locator).toBe('parent');
 });
 it.each(['4.16(а)','4.16 (а)','4.16 а)','4.16.а','4.16 «а»'])('accepts explicit lettered code %s and prefers the existing parent locator',point_code=>{
  const groups=groupExplanationRules([{...child,point_code},parent]);
  expect(groups).toHaveLength(1);expect(groups[0].anchor.locator).toBe('parent');
 });
 it('collects a nonadjacent fragment under its exact point while keeping group order stable',()=>{
  const other={...parent,block_id:3,point_code:'4.14',locator:'other'};
  const groups=groupExplanationRules([parent,other,child]);
  expect(groups.map(g=>g.pointCode)).toEqual(['4.16','4.14']);expect(groups[0].rules).toEqual([parent,child]);
 });
 it('does not merge different points or numeric descendants with similar wording',()=>{
  expect(groupExplanationRules(['8.7','8.7.3','8.7.4'].map((point_code,index)=>({...parent,block_id:index,section_number:8,point_code})))).toHaveLength(3);
 });
 it('keeps signs, markings, sections and different normative editions distinct',()=>{
  for(const section_number of [33,34])expect(groupExplanationRules(['3.1','3.1.1'].map((point_code,index)=>({...parent,block_id:index,section_number,point_code})))).toHaveLength(2);
  expect(groupExplanationRules([parent,{...parent,section_number:33}])).toHaveLength(2);
  expect(groupExplanationRules([parent,{...parent,edition_date:'2025-01-01'}])).toHaveLength(2);
 });
 it('does not infer a common point for unrelated unnumbered scope blocks',()=>{
  expect(groupExplanationRules([parent,child].map(r=>({...r,section_number:33,point_code:''})))).toHaveLength(2);
 });
 it('removes only exact repeated block occurrences; distinct blocks/learner text survive',()=>{
  const sameBodyNewBlock={...parent,block_id:3,locator:'another'};
  const editedApplication={...parent,application_text:'Another unique explanation.'};
  expect(groupExplanationRules([parent,{...parent},sameBodyNewBlock,editedApplication])[0].rules)
   .toEqual([parent,sameBodyNewBlock,editedApplication]);
 });
 it('does not modify source data and uses the first known block when no parent is present',()=>{
  const input=[Object.freeze(child)],before=JSON.stringify(input);
  expect(groupExplanationRules(input)[0].anchor).toEqual(child);expect(JSON.stringify(input)).toBe(before);
 });
 it('suppresses only generic or exactly repeated captions, preserving distinct scenes',()=>{
  const input=[image,{...image,id:11},{...image,id:12,title:'Different scene'},
   {...image,id:13,title:'Приклад застосування наведеного правила.'}];
  expect([...redundantIllustrationTitles(input)]).toEqual([11,13]);expect(input).toHaveLength(4);
 });
});
