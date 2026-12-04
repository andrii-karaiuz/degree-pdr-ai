import type {Pack,Vault} from './storage';

export function offlinePracticeProgress(data:Vault,pack:Pack){
  const known=new Map(data.progress.map(item=>[item.id,{...item}]));
  const original=new Map(data.progress.map(item=>[item.id,item.latest_answered_at]));
  const answers=data.runs.flatMap(run=>run.answers.slice(run.includedInSnapshot??0));
  const keys=new Map(pack.content.questions.map(q=>[q.id,q.correct_ordinal]));
  for(const answer of answers){
    const expected=keys.get(answer.question_id);
    if(expected===undefined||!data.snapshotRefreshed&&Date.parse(original.get(answer.question_id)??'')>=Date.parse(answer.recorded_at))continue;
    const item=known.get(answer.question_id)??{id:answer.question_id,attempt_count:0,correct_count:0,mistake_count:0,
      latest_correct:null,latest_answered_at:null};
    const correct=expected===answer.ordinal;
    const latest=!item.latest_answered_at||Date.parse(item.latest_answered_at)<=Date.parse(answer.recorded_at);
    known.set(answer.question_id,{...item,attempt_count:item.attempt_count+1,correct_count:item.correct_count+Number(correct),
      mistake_count:item.mistake_count+Number(!correct),latest_correct:latest?correct:item.latest_correct,
      latest_answered_at:latest?answer.recorded_at:item.latest_answered_at});
  }
  return known;
}
