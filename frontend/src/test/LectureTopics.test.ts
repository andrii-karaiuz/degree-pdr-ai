import { describe,expect,it } from 'vitest';
import { lectureTopicsFromSections } from '../lectureTopics';
import type { Lecture,RuleBlock,SectionDocument } from '../theory';
const blocks:RuleBlock[]=[{id:1,locator:'synthetic-1',number:'2.3',body:'Synthetic parent',kind:'clause',group_code:null,source_anchor:null,cells:null},
  {id:2,locator:'synthetic-2',number:'a)',body:'Synthetic paragraph',kind:'paragraph',group_code:null,source_anchor:null,cells:null},
  {id:3,locator:'synthetic-3',number:'2.4',body:'Synthetic next',kind:'clause',group_code:null,source_anchor:null,cells:null}];
const documents={2:{section:{number:2,title:'Synthetic section',blocks,groups:[]}} as unknown as SectionDocument};
describe('legacy lecture theory compatibility',()=>{
  it('uses explicit section IDs and never adds similarly worded unrelated sections',()=>{
    const video={mappings:[{section_number:2,section_title:'Synthetic section',group_code:''}],segments:[],chapters:[{start_seconds:20,title:'Розділ 20. Unrelated'}]} as unknown as Lecture;
    const topics=lectureTopicsFromSections(video,documents);
    expect(topics).toHaveLength(1);expect(topics[0].block_ids).toEqual([1,2,3]);expect(topics[0].start_seconds).toBeNull();
  });
  it('supports the legacy locator reference and includes the complete parent clause',()=>{
    const video={mappings:[],chapters:[],segments:[{start_seconds:55,title:'Synthetic fragment',references:[{section_number:2,locator:'synthetic-2'}]}]} as unknown as Lecture;
    const topics=lectureTopicsFromSections(video,documents);
    expect(topics[0].block_ids).toEqual([1,2]);expect(topics[0].start_seconds).toBe(55);
  });
  it('filters an explicitly mapped sign group without adding other sign groups',()=>{
    const doc={33:{section:{number:33,groups:[{code:'33.1',title:'Synthetic sign group'}],blocks:[{...blocks[0],group_code:'33.1'},{...blocks[1],group_code:'33.2'}]}}} as unknown as Record<number,SectionDocument>;
    const video={mappings:[{section_number:33,group_code:'33.1',section_title:'Synthetic signs'}],chapters:[],segments:[]} as unknown as Lecture;
    expect(lectureTopicsFromSections(video,doc)[0].block_ids).toEqual([1]);
  });
});
