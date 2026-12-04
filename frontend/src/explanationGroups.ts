import type {RuleIllustration} from './theory';

export interface ExplanationRule {
  block_id:number;point_code:string;body:string;section_number:number;
  locator:string;application_text:string;edition_date:string;
}
export type ExplanationIllustration=RuleIllustration&{block_id:number};
export interface ExplanationRuleGroup {
  key:string;pointCode:string;section:number;editionDate:string;
  anchor:ExplanationRule;rules:ExplanationRule[];
}

function pointCode(rule:ExplanationRule):string {
  const code=rule.point_code.trim();
  // Sign and marking numbers identify separate objects. Do not truncate their
  // numbers, or infer a common norm from their names/body text.
  if(rule.section_number===33||rule.section_number===34)return code;
  // An explicitly lettered subpoint belongs to its numbered parent. Numeric
  // descendants (8.7.3, 8.7.4, etc.) remain independent points.
  return code.replace(/\s*(?:\([а-яіїєґa-z]\)|[«“"][а-яіїєґa-z][»”"]|[.\s]+[а-яіїєґa-z]\)?)\s*$/iu,'');
}

export function groupExplanationRules(rules:ExplanationRule[]):ExplanationRuleGroup[] {
  const groups=new Map<string,ExplanationRuleGroup>();
  const seen=new Map<string,Set<string>>();
  for(const rule of rules){
    const point=pointCode(rule);
    // An unnumbered appendix/scope block has no proven common parent. Keep it
    // separate by its stable block identity, even if its wording is similar.
    const identity=point?['point',point]:['block',rule.block_id,rule.locator];
    const key=JSON.stringify([rule.section_number,rule.edition_date,...identity]);
    let group=groups.get(key);
    if(!group){
      group={key,pointCode:point,section:rule.section_number,editionDate:rule.edition_date,anchor:rule,rules:[]};
      groups.set(key,group);seen.set(key,new Set());
    }
    const fragment=JSON.stringify([rule.block_id,rule.locator,rule.body,rule.application_text]);
    if(seen.get(key)!.has(fragment))continue;
    seen.get(key)!.add(fragment);group.rules.push(rule);
    // Prefer the actual numbered parent for the shared theory link when it
    // exists in the response. Otherwise keep the first proven block locator.
    const start=rule.body.trimStart();
    if(point&&start.startsWith(point+'.')&&/^(?:\s|$)/.test(start.slice(point.length+1)))group.anchor=rule;
  }
  return [...groups.values()];
}

export function redundantIllustrationTitles(items:ExplanationIllustration[]):ReadonlySet<number> {
  const hidden=new Set<number>(),seen=new Set<string>();
  for(const image of items){
    const title=(image.title||'').trim().replace(/\s+/g,' ');
    if(/^Приклад застосування наведеного правила[.!]?$/iu.test(title)||seen.has(title))hidden.add(image.id);
    seen.add(title);
  }
  return hidden;
}
