import type { Lecture, LectureTheoryTopic, SectionDocument } from './theory';

// Older running API instances do not yet send theory_topics. Resolve their
// explicit mappings and verified block references against the actual sections.
// No keyword matching, copied text or inferred timestamps.
export function lectureTopicsFromSections(video:Lecture,documents:Record<number,SectionDocument>):LectureTheoryTopic[]{
  const topics:(LectureTheoryTopic&{order:number})[]=[],covered=new Set<number>();
  const segments=video.segments??[],chapters=video.chapters??[];
  for(const [index,m] of video.mappings.entries()){
    const section=documents[m.section_number]?.section;if(!section)continue;
    const group=m.group_code||null,blocks=section.blocks.filter(b=>!group||b.group_code===group);
    if(!blocks.length)continue;
    const ids=blocks.map(b=>b.id);ids.forEach(id=>covered.add(id));
    const chapter=chapters.find(c=>(group?new RegExp('^Група\\s+'+group.split('.').at(-1)+'(?!\\d)','i'):new RegExp('^Розділ\\s+'+m.section_number+'(?!\\d|\\.\\d)','i')).test(c.title));
    const linked=segments.filter(s=>s.references.some(r=>r.section_number===m.section_number&&blocks.some(b=>r.block_id===b.id||r.locator===b.locator)));
    topics.push({id:group?`group-${group}`:`section-${m.section_number}`,section_number:m.section_number,
      title:`${group??m.section_number}. ${group?(section.groups.find(g=>g.code===group)?.title??m.section_title):m.section_title}`,
      block_ids:ids,group_code:group,start_seconds:chapter?.start_seconds??null,basis:'existing_api_explicit_mapping',
      order:chapter?.start_seconds??Math.min(...linked.map(s=>s.start_seconds),100000+index)});
  }
  for(const s of segments)for(const ref of s.references){
    const blocks=documents[ref.section_number]?.section.blocks??[];
    const at=blocks.findIndex(b=>ref.block_id===b.id||ref.locator===b.locator);
    if(at<0||covered.has(blocks[at].id))continue;
    let first=at,last:number;
    while(first>0&&!['clause','group'].includes(blocks[first].kind))first--;
    last=first+1;while(last<blocks.length&&!['clause','group'].includes(blocks[last].kind))last++;
    const ids=blocks.slice(first,last).map(b=>b.id);ids.forEach(id=>covered.add(id));
    topics.push({id:`clause-${blocks[first].id}`,section_number:ref.section_number,
      title:`${blocks[first].number??ref.locator}. ${s.title??''}`,block_ids:ids,group_code:null,
      start_seconds:s.start_seconds,basis:'existing_api_verified_block_reference',order:s.start_seconds});
  }
  return topics.sort((a,b)=>a.order-b.order).map(({order:_,...topic})=>topic);
}

export function lectureSectionNumbers(video:Lecture):number[]{
  return [...new Set([...video.mappings.map(m=>m.section_number),...(video.segments??[]).flatMap(s=>s.references.map(r=>r.section_number))])]
    .filter(n=>Number.isInteger(n)&&n>=1&&n<=34);
}
