// Presentation only: retain the stored editorial texts and their publication
// hashes. Never infer redundancy from keywords or similarity scores.
export function sourceMetadata(title:string,section:string){
 const technicalTitle=/^ПДР\s*[·•]\s*(?:[nп]\d+|\d+(?:\.\d+)*(?:\s*[а-яіїєґ]\)?)?)$/iu.test(title.trim())
  ||title.trim()==='ПДР України: пункти, зазначені в поясненні';
 const technicalSection=section.trim()==='Правило, умови застосування та наявні відмінності від формулювання тесту пояснені в погодженому тексті.'
  ||/^Джерело, наведене для запитання [\d.:]+; норми та умови зазначені у погодженому поясненні\.?$/u.test(section.trim());
 return {title:technicalTitle?'':title,section:technicalSection?'':section};
}

// Each removal was checked against the complete paired learner/note texts.
// Literal matching on both sides makes changed future wording fail closed.
// Only redundant explanation sentences are omitted; notes are never edited.
const overlaps=[
 {
  note:'Чинний п. 9.8 ПДР вимагає ввімкнених денних ходових вогнів поза населеними пунктами протягом усього року, а за їх відсутності в конструкції — ближнього світла фар.',
  repeated:'Тепер, згідно з пунктом 9.8 ПДР України, на всіх механічних транспортних засобах під час руху поза населеними пунктами денні ходові вогні повинні бути ввімкнені протягом усього року, а якщо вони не передбачені конструкцією транспортного засобу — необхідно використовувати ближнє світло фар.',
 },
 {
  note:'Старі дати на рисунку не дозволяють їхати без належного світла влітку.',
  repeated:'Дати на старій ілюстрації не є чинним сезонним дозволом їхати без світла: поза населеними пунктами денні ходові вогні, а за їх відсутності ближнє світло, потрібні цілий рік.',
 },
 {
  note:'У тесті очікується 110 км/год, але сама назва «дорога для автомобілів» не встановлює цієї швидкості.',
  repeated:'За самим зображеним знаком визначити цю швидкість неможливо: на іншій позаміській дорозі для автомобілів загальна межа для такого легковика становить 90 км/год.',
 },
 {
  note:'Для автобуса від 3,5 до 5 т саме цей підпункт не є підставою вимагати два упори.',
  repeated:'Водночас маса в умові неточна: вимога ПДР стосується автобусів понад 5 т; число 3,5 т у цьому підпункті належить до вантажних автомобілів. Для автобуса масою від 3,5 до 5 т цей підпункт сам по собі не встановлює такої вимоги.',
 },
 {
  note:'Під час вивчення будови двигуна не зводьте призначення оливи до одного охолодження.',
  repeated:'Отже, охолодження є однією з функцій, а не єдиним призначенням.',
 },
 {
  note:'Рівно п’ять років задовольняє цю вимогу.',
  repeated:'Запам’ятати потрібно точну норму: стаж не менше п’яти років, а не обов’язково більше п’яти.',
 },
];

export function learnerCopy(text:string,note=''):string {
 let result=text;
 for(const pair of overlaps)if(note.includes(pair.note))result=result.replace(pair.repeated,'');
 const seen=new Set<string>();
 const noteParagraphs=new Set(note.split(/\n\s*\n/).map(p=>p.trim()).filter(Boolean));
 return result.split(/\n\s*\n/).map(p=>p.trim()).filter(p=>{
  if(!p||seen.has(p))return false;
  seen.add(p);
  return !noteParagraphs.has(p);
 }).join('\n\n');
}
