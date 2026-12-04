import { useEffect, useState } from 'react';
import { accountCall } from '../accountApi';
import { questionLink } from '../questionLinks';
import { ruleLink } from '../theory';
import { formatReviewDay, ruleTitle } from './PersonalReview';
import { Loading, Notice } from './Shared';

const reasons={
  repeated_errors:'Є повторні невиправлені помилки',
  many_errors:'Є кілька актуальних помилок',
  recent_review_errors:'Останнє повторення виявило труднощі',
  stable_correct:'Стабільно правильні відповіді на різні запитання правила',
  theory_seen:'Правило відкривали в теорії',
  older_practice:'Від останнього вивчення минуло щонайменше 30 днів',
  reinforce:'Потрібне закріплення правила',
};
type Selected={id:number;source_key:string;body:string;mistake:boolean;rule:number|null};
const groupingReasons={
  related_concepts:'Об’єднано споріднені поняття',separate_workload:'Розділено через обсяг матеріалу',
  separate_repeated_errors:'Розділено через повторні помилки',single_rule:'Окреме правило',
  question_practice:'Добірка за власними відповідями',thematic_material:'Тематичний навчальний матеріал',
  gradual_adjustment:'Розмір змінено поступово',
};
type ReviewRule={block_id:number;title:string;sign:string|null;locator:string;section_number:number};
const coachingStates={neutral:'Нейтральний стан',difficult:'Труднощі',confident:'Впевнене засвоєння'};
const coachingReasons={
  insufficient_rule_history:'Замало різних запитань правила для висновку',
  mixed_rule_evidence:'Результати змішані або охоплюють замало навчальних днів',
  repeated_rule_errors:'Щонайменше дві актуальні помилки, одна з них повторна',
  low_rule_accuracy:'Низька правильність на достатній вибірці різних запитань',
  rule_review_errors:'Помилка залишилася після невдалого повторення',
  consistent_rule_accuracy:'Висока правильність на різних запитаннях за кілька днів',
  paired_rule_errors:'У спільному блоці повторилися помилки в обох поняттях',
  block_errors:'Кілька помилок у завершених блоках цього правила',
  conflicting_block_results:'Останній результат суперечить попереднім успіхам',
  recovering_rule_accuracy:'Два успішні блоки після труднощів',
  consistent_block_accuracy:'Стабільно правильні відповіді в кількох блоках',
};
type Coaching = {state:keyof typeof coachingStates;version:string;
  rules:Record<string,{state:keyof typeof coachingStates;reason:keyof typeof coachingReasons;observed:number;wrong:number;
    repeated:number;days:number;recent_accuracy?:number|null;observations?:{answered:number;wrong:number}[]}>;
  timing:{status:'disabled'|'not_authorized'|'insufficient_samples'|'available';matched:number}};
const timingStates={
  disabled:'Активний час недоступний. Облік вимкнено.',
  not_authorized:'Активний час недоступний для цього акаунта за налаштуваннями згоди.',
  insufficient_samples:'Для активного часу бракує порівнянних вимірів.',
  available:'Є порівнянні виміри активного часу.',
};
type AdaptiveStage={position:number;section:number;title:string;questions:Selected[];rules:ReviewRule[];
  reason:keyof typeof groupingReasons;decision:{
  reason:keyof typeof reasons;target:number;theory:'brief'|'full'|'none';
  coaching?:Coaching;planner_policy?:string;strategy?:string;strategy_reason?:string;curriculum?:Curriculum;
  learning_state?:LearningState;behavior?:Behavior;
  evidence:{linked:number;answered:number;correct_once:number;correct:number;wrong:number;accuracy:number|null;current_errors:number;
    repeated_errors:number;days_since_study:number|null;last_reviews:{answered:number;wrong:number}[];
    topics:{accuracy:number|null};exams:{completed:number;passed:number}};
}};
type Curriculum={title?:string|null;reason:keyof typeof groupingReasons;family?:{rationale:string};
  separation?:keyof typeof groupingReasons|null};
type LearningState={version:string;question_observations:number;questions_seen_in_review:number;size_reason:string;theory_reason:string;
  priority_reason:string;selected_size:number;optional_status:string;
  overall:{confidence:string;questions:number;days:number;completed_sample:number;trend:string}};
type Behavior={priority_supported:boolean;priority_changed:boolean;guided_theory:boolean;
  rules:Record<string,{flags:string[];observations:number;valid_timing:number}>};
type SavedLesson={id:string;section_number:number;study_day:string;completed_at:string|null;
  algorithm_version:string;policy_version:string|null;stages:{position:number;question_ids:number[];question_rules:Record<string,number|null>;
    rules:{id:number;title:string;section_number:number;locator:string|null}[];next_day:string|null;
    decision:{strategy?:string;strategy_reason?:string;curriculum?:Curriculum;coaching?:Coaching;
      learning_state?:LearningState;behavior?:Behavior}|null}[]};
const strategyReasons:Record<string,string>={
  limited_history:'Обмежена історія навчання',enough_history:'Достатня історія навчання',
  administrator_comparison:'Порівняння адміністратора',comparison:'Симуляція добору',resume_legacy:'Відновлено попередній план',
};
const queueReasons={
  categories:'Поза вибраними категоріями',active_lesson:'Закріплене за незавершеним заняттям',
  no_answer:'Немає відповіді',corrected:'Остання відповідь правильна, помилку виправлено',
  no_schedule:'Немає призначеного інтервалу',not_due:'Ще не настав день повторення',
  due_mistake:'Додано через актуальну помилку',due_reinforcement:'Додано за інтервалом закріплення',
};
type QueueRow={question_id:number;source_key:string;section_number:number;latest_answered_at:string;latest_correct:boolean;
  block_id:number|null;stage_type:'theory'|'questions'|'thematic';due_on:string|null;due:boolean;due_today:boolean;
  reason:keyof typeof queueReasons};
type Preview = {study_day:string;categories:string[];queue:QueueRow[];
  layouts:{analytical:AdaptiveStage[];adaptive:AdaptiveStage[];behavioral?:AdaptiveStage[]};
  automatic:{strategy:'analytical'|'adaptive';unique_questions:number;study_days:number};
  adjustments:{section_number:number;position:number;reason:string;coaching?:Coaching;
    volume:{previous_size:number;next_size:number;gradual?:boolean}}[];
  algorithms:{analytical:string;adaptive:string};policy_version?:string;saved_lessons?:SavedLesson[];
  comparison?:{as_of:string;optional_status:string;strategies:Record<string,{
    stages:number;theory_transitions:number;size_changes:number[];optional_changes:number}>}};
const answerDate=new Intl.DateTimeFormat('uk-UA',{dateStyle:'medium',timeStyle:'short',timeZone:'Europe/Kyiv'});

function QueueDetails({rows}:{rows:QueueRow[]}){
  const [query,setQuery]=useState('');
  const [onlyErrors,setOnlyErrors]=useState(true);
  const filter=query.trim().toLowerCase();
  const matches=rows.filter(row=>(!onlyErrors||!row.latest_correct)&&
    (!filter||row.source_key.includes(filter)||String(row.question_id)===filter));
  return <details className="review-stage-evidence">
    <summary>Діагностика черги</summary>
    <div className="account-fields">
      <label>Номер або ID запитання<input type="search" value={query} onChange={event=>setQuery(event.target.value)}/></label>
      <label><input type="checkbox" checked={onlyErrors} onChange={event=>setOnlyErrors(event.target.checked)}/> Лише актуальні помилки</label>
    </div>
    {matches.length?<ul>{matches.map(row=><li key={row.question_id}>
      <strong>Розділ {row.section_number} · № {row.source_key} · ID {row.question_id}</strong>
      <p>{answerDate.format(new Date(row.latest_answered_at))} · {row.latest_correct?'Остання відповідь правильна':'Актуальна помилка'}</p>
      <p>{row.stage_type==='thematic'?'Підтверджено тематичний матеріал':row.stage_type==='theory'?
        'Підтверджено зв’язок із теорією · Етап із теорією':'Етап запитань · Без підтвердженого зв’язку з теорією'}</p>
      <p>{row.due_on?formatReviewDay(row.due_on):'Дату не призначено'}
        {row.due_on&&` · ${row.due_today?'Термін настав':row.due?'Термін настане наступного навчального дня':'Термін ще не настав'}`}
        {' · '}{queueReasons[row.reason]}</p>
    </li>)}</ul>:<p>Запитань за цим фільтром немає.</p>}
  </details>;
}

function PreviewQuestions({questions,rules}:{questions:Selected[];rules:ReviewRule[]}){
  return <details className="review-stage-evidence">
    <summary>Запитання добірки</summary>
    <ol>{questions.map(question=><li key={question.id}>
      <a href={questionLink(question.source_key)}>№ {question.source_key}</a>{' '}
      {question.body}{question.mistake&&<small> · Актуальна помилка</small>}
      {rules.length>1&&<small> · {rules.find(rule=>rule.block_id===question.rule)?.title}</small>}
    </li>)}</ol>
  </details>;
}

function CoachingEvidence({coaching,rules=[],thematicTitle,showTiming=true}:{
  coaching:Coaching;rules?:ReviewRule[];thematicTitle?:string;showTiming?:boolean;
}){
  return <>
    <ul>{Object.entries(coaching.rules).map(([key,rule])=><li key={key}>
      {rules.find(ref=>String(ref.block_id)===key)?.title??(key==='none'?'Повторення запитань':
        key.startsWith('-')?thematicTitle??'Тематичний матеріал':`Правило ID ${key}`)}.{' '}
      {coachingReasons[rule.reason]}. Різних запитань у вибірці за 90 днів — {rule.observed}.
      {rule.observed>0&&` Помилок ${rule.wrong}, повторних ${rule.repeated}, навчальних днів ${rule.days}.`}
      {typeof rule.recent_accuracy==='number'&&` Правильність останніх спроб: ${Math.round(rule.recent_accuracy*100)} %.`}
      {!!rule.observations?.length&&` Завершені блоки (правильних з усіх) ${rule.observations.map(o=>`${o.answered-o.wrong}/${o.answered}`).join(', ')}.`}
    </li>)}</ul>
    {showTiming&&<p>{timingStates[coaching.timing.status]}
      {coaching.timing.matched>0&&` Час вплинув лише на порядок актуальних помилок (${coaching.timing.matched}).`}</p>}
  </>;
}

function StageEvidence({decision,rules,thematicTitle}:{
  decision:AdaptiveStage['decision'];rules:ReviewRule[];thematicTitle?:string;
}){
  const {evidence}=decision;
  return <details className="review-stage-evidence">
    <summary>Показники добору</summary>
    <LearningEvidence state={decision.learning_state} behavior={decision.behavior}/>
    {decision.coaching&&<CoachingEvidence coaching={decision.coaching} rules={rules} thematicTitle={thematicTitle}
      showTiming={!decision.learning_state}/>}
    {decision.curriculum?.family&&<p>{decision.curriculum.family.rationale}</p>}
    {decision.coaching&&<p>Орієнтир блоку — {decision.target} запитань. {decision.theory==='brief'?
      'Для впевнено засвоєних правил повний текст відкривається за потреби.':decision.theory==='none'?
      'Добірка має лише запитання через відсутність підтвердженої теорії.':
      thematicTitle?(decision.coaching.state==='difficult'?'Навчальний текст містить уточнення до понять добірки.':
        'Показано навчальний текст із джерелами.'):
      decision.coaching.state==='difficult'?'Повний текст і більше ілюстрацій допомагають зосередитися на труднощах.':
      'Показано нормативний текст та основні ілюстрації.'}</p>}
    <ul>
      <li>Є попередні відповіді на {evidence.answered} із {evidence.linked} запитань добору. Хоча б раз правильних — {evidence.correct_once}.</li>
      <li>Спроб правильних — {evidence.correct}, помилкових — {evidence.wrong}. Актуальних помилок — {evidence.current_errors}, повторних — {evidence.repeated_errors}.</li>
      {evidence.accuracy!==null&&<li>Правильних спроб за правилом — {Math.round(evidence.accuracy*100)} %.</li>}
      {evidence.days_since_study!==null&&<li>Днів від останнього вивчення правила — {evidence.days_since_study}.</li>}
      {evidence.last_reviews.length>0?<li>Правильних відповідей в останніх повтореннях — {evidence.last_reviews.map(r=>`${r.answered-r.wrong}/${r.answered}`).join(', ')}.</li>:
        decision.coaching&&<li>Немає завершених повторень за першим правилом блоку.</li>}
      {!decision.coaching&&evidence.topics.accuracy!==null&&<li>Правильних спроб у пов’язаних темах — {Math.round(evidence.topics.accuracy*100)} %.</li>}
      {!decision.coaching&&!!evidence.exams.completed&&<li>Останні іспити в обраних категоріях — складено {evidence.exams.passed} із {evidence.exams.completed}.</li>}
    </ul>
  </details>;
}

const confidenceLabels:Record<string,string>={
  insufficient:'Недостатньо історії',mixed:'Суперечливі дані',sufficient:'Достатньо для обережної оцінки',stable:'Стабільні результати',
};
const optionalLabels:Record<string,string>={
  disabled:'Поведінковий аналіз вимкнено або політику не налаштовано.',
  not_authorized:'Чинної згоди на додаткові дані немає.',
  insufficient_samples:'Недостатньо достовірних додаткових спостережень.',
  available:'Додаткові сигнали перевірено з чинною згодою.',
};
const detailReasons:Record<string,string>={
  standard_volume:'Стандартний обсяг',related_concepts:'Пов’язані поняття в одному блоці',
  separate_workload:'Враховано обсяг матеріалу',separate_repeated_errors:'Є повторні труднощі',
  gradual_adjustment:'Поступова зміна обсягу',knowledge_state_changed:'Змінився стан засвоєння',
  stable_accuracy:'Компактна теорія за стабільних відповідей',checked_material:'Повний перевірений матеріал',
  no_reviewed_material:'Повторення з поясненням після відповіді',
  confirmed_errors:'Пріоритет підтверджених помилок',scheduled_review:'Настав інтервал повторення',
};
const behaviorFlags:Record<string,string>={
  slow_wrong:'Повільні помилкові відповіді на порівнянних запитаннях',
  repeated_skips:'Повторні пропуски в різних заняттях',
  explanations_after_errors:'Перегляд пояснень після повторних помилок',
};
function LearningEvidence({state,behavior}:{state?:LearningState;behavior?:Behavior}){
  if(!state)return null;
  return <>
    <p>{state.version} · {confidenceLabels[state.overall.confidence]} · {state.overall.questions} запитань за {state.overall.days} дн.</p>
    <p>{state.selected_size} зап. · {detailReasons[state.size_reason]} · {detailReasons[state.theory_reason]} · {detailReasons[state.priority_reason]}.</p>
    <p>Спостережень у добірці — {state.question_observations}, з попереднім повторенням — {state.questions_seen_in_review}.</p>
    {behavior?<ul>{Object.entries(behavior.rules).map(([key,item])=><li key={key}>
      Спостережень {item.observations}, придатних вимірювань часу {item.valid_timing}.
      {item.flags.length>0&&' '+item.flags.map(flag=>behaviorFlags[flag]).join(' · ')+'.'}
    </li>)}</ul>:<p>{state.optional_status==='available'?'Додаткові дані для цього етапу відсутні або строк їх зберігання закінчився.':
      optionalLabels[state.optional_status]}</p>}
    {behavior&&<p>{behavior.priority_changed?'Піднято пріоритет серед блоків з однаковою терміновістю. ':''}
      {behavior.guided_theory?'У теорії доступно більше перевірених ілюстрацій. ':
        !behavior.priority_changed?'Збережено добір за результатами. Додаткові спостереження самі по собі не визначають труднощі.':''}</p>}
    <p>Фоновий час, повернення, збільшення зображень, курсор і відкриття відео не впливають на оцінку.</p>
  </>;
}

function ComparisonStages({stages,adaptive}:{stages:AdaptiveStage[];adaptive:boolean}){
  return <>{stages.map(stage=><article key={`${stage.section}-${stage.position}`}>
    <p className="review-path">Розділ {stage.section} · Блок {stage.position}</p>
    <h4>{stage.title}</h4>
    <p>{groupingReasons[stage.reason]} · Запитань: {stage.questions.length}</p>
    <p>{stage.decision.strategy==='adaptive'?'Адаптивний добір':'Аналітичний добір'} · {stage.decision.planner_policy}
      {stage.decision.curriculum?.separation&&` · ${groupingReasons[stage.decision.curriculum.separation]}`}</p>
    {stage.rules.length>0&&<ul>{stage.rules.map(rule=><li key={rule.block_id}>
      <a href={ruleLink(rule.section_number,rule.locator)}>{ruleTitle(rule)}</a>
    </li>)}</ul>}
    {adaptive&&<><p>{stage.decision.coaching?coachingStates[stage.decision.coaching.state]:reasons[stage.decision.reason]}</p>
      <StageEvidence decision={stage.decision} rules={stage.rules}
        thematicTitle={stage.reason==='thematic_material'?stage.title:undefined}/></>}
    <PreviewQuestions questions={stage.questions} rules={stage.rules}/>
  </article>)}</>;
}

function SavedReviews({lessons}:{lessons:SavedLesson[]}){
  if(!lessons.length)return null;
  return <details className="review-stage-evidence">
    <summary>Плани, збережені в PostgreSQL</summary>
    {lessons.map(lesson=><details key={lesson.id} className="review-stage-evidence">
      <summary>Розділ {lesson.section_number} · {formatReviewDay(lesson.study_day)} · {lesson.stages.length} етапів
        {' · '}{lesson.completed_at?'Завершено':'Відновлюється з цього плану'}</summary>
      <p>{lesson.policy_version??lesson.algorithm_version} · {lesson.algorithm_version}</p>
      <ol>{lesson.stages.map(stage=><li key={stage.position}>
        <strong>{stage.decision?.curriculum?.title??stage.rules[0]?.title??'Запитання для повторення'}</strong>
        {stage.decision?.curriculum&&<p>{groupingReasons[stage.decision.curriculum.reason]}
          {stage.decision.curriculum.separation&&` · ${groupingReasons[stage.decision.curriculum.separation]}`}</p>}
        {stage.decision?.strategy_reason&&<p>{strategyReasons[stage.decision.strategy_reason]??stage.decision.strategy_reason}</p>}
        {stage.rules.length>0&&<ul>{stage.rules.map(rule=><li key={rule.id}>
          {rule.locator?<a href={ruleLink(rule.section_number,rule.locator)}>{rule.title}</a>:rule.title}
          {' · ID '}{rule.id}</li>)}</ul>}
        <p>Запитання {stage.question_ids.map(id=>`${id}${stage.question_rules[id]? ` → ${stage.question_rules[id]}`:''}`).join(' · ')}</p>
        {stage.next_day&&<p>Наступне повторення — {formatReviewDay(stage.next_day)}</p>}
        {stage.decision?.curriculum?.family&&<p>{stage.decision.curriculum.family.rationale}</p>}
        <LearningEvidence state={stage.decision?.learning_state} behavior={stage.decision?.behavior}/>
        {stage.decision?.coaching&&<CoachingEvidence coaching={stage.decision.coaching} showTiming={!stage.decision.learning_state}
          rules={stage.rules.map(rule=>({block_id:rule.id,title:rule.title,section_number:rule.section_number,
            locator:rule.locator??'',sign:null}))}/>}
      </li>)}</ol>
    </details>)}
  </details>;
}

export function AdminReviewPreview({identity,onClose}:{identity:string;onClose:()=>void}){
  const [data,setData]=useState<Preview>();
  const [error,setError]=useState('');
  const [revision,retry]=useState(0);
  useEffect(()=>{
    let active=true;
    setError('');setData(undefined);
    void accountCall<Preview>('/review/preview/'+identity).then(value=>{if(active)setData(value);})
      .catch(failure=>{if(active)setError((failure as Error).message);});
    return()=>{active=false;};
  },[identity,revision]);
  return <section className="admin-user-section admin-review-preview" aria-labelledby="review-preview-title">
    <h3 id="review-preview-title">Повторення на завтра</h3>
    <p className="cabinet-muted">Симуляція за збереженою історією акаунта. Зміни не записуються.</p>
    {error?<Notice retry={()=>retry(value=>value+1)}>{error}</Notice>:!data?<Loading text="Розраховуємо добірку…"/>:<>
      <p><strong>{formatReviewDay(data.study_day)}</strong> · з 02:00 за Києвом
        {data.categories.length>0&&` · Категорії ${data.categories.join(', ')}`}</p>
      <QueueDetails rows={data.queue??[]}/>
      <SavedReviews lessons={data.saved_lessons??[]}/>
      <p>Стан оцінюється окремо для кожного правила або тематичного матеріалу
        {' · '}{data.automatic.unique_questions} унікальних запитань · навчальних днів {data.automatic.study_days}</p>
      {!!data.adjustments.length&&<details className="review-stage-evidence">
        <summary>Зміни обсягу в заняттях</summary>
        <ul>{data.adjustments.map((change,index)=><li key={index}>
          Розділ {change.section_number}, блок {change.position}.{' '}
          {change.volume.next_size>change.volume.previous_size?'Розширено наступну добірку':
            change.volume.next_size<change.volume.previous_size?'Зменшено обсяг наступного блоку':'Оновлено добірку'}{' '}
          ({change.volume.previous_size} → {change.volume.next_size}).
          {change.volume.gradual&&' За один крок обсяг змінено щонайбільше на два запитання.'}
          {change.coaching&&<><p>{coachingStates[change.coaching.state]}</p><CoachingEvidence coaching={change.coaching}/></>}
        </li>)}</ul>
      </details>}
      {!data.categories.length?<p>В акаунті не вибрано категорій навчання.</p>:!data.layouts.analytical.length?
        <p>За поточною історією на цю дату немає запланованих повторень.</p>:
        <div className="review-comparison review-comparison-trial">
          {([['analytical','A · Базове аналітичне'],['adaptive','B · Експертне'],['behavioral','C · З поведінковими сигналами']] as const)
            .map(([key,label])=>{
              const metrics=data.comparison?.strategies[key];
              return <div key={key}><h5>{label}</h5>
                {metrics&&<p className="cabinet-muted">{metrics.stages} етапів · переходів із теорії {metrics.theory_transitions}
                  {key==='behavioral'&&` · змін за сигналами ${metrics.optional_changes}`}</p>}
                {key==='behavioral'&&data.comparison&&<p className="cabinet-muted">{optionalLabels[data.comparison.optional_status]}</p>}
                <ComparisonStages stages={data.layouts[key]??data.layouts.adaptive} adaptive={key!=='analytical'}/>
              </div>;
            })}
        </div>}
    </>}
    <a className="text-button" href="#tests/review/demo">Тестовий режим повторення</a>
    <button type="button" className="text-button" onClick={onClose}>Закрити симуляцію</button>
  </section>;
}
