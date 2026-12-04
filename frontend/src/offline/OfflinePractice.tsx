import {ArrowLeft,ChevronRight} from 'lucide-react';
import {useCallback,useEffect,useMemo,useRef,useState} from 'react';
import {Quiz} from '../components/Quiz';
import {Results} from '../components/Results';
import {TestFormats} from '../components/TestFormats';
import {TestSettings,questionCount} from '../components/TestSettings';
import {TopicPicker} from '../components/TopicPicker';
import {TheoryBlocks} from '../components/TheoryBlocks';
import {QuestionSearch} from '../components/QuestionSearch';
import {QuestionCollection} from '../components/QuestionCollection';
import {DifficultQuestions} from '../components/DifficultQuestions';
import type {SearchState} from '../components/QuestionSearch';
import {Notice} from '../components/Shared';
import type {TestProgress} from '../components/Layout';
import type {AnswerResult,CategoryCode,DifficultyList,QuestionFilter,SearchSpec,Session,TestSize,Topic} from '../types';
import {CATEGORY_CODES} from '../types';
import type {Preferences} from '../preferences';
import {recordTime} from './service';
import type {Unlocked} from './service';
import type {OfflineRun,Source,Vault} from './storage';
import {useMedia} from './media';
import {offlinePracticeProgress} from './progress';
import {localNormativeRules, normativeNumber} from '../theory';
import {LearnerText} from '../components/ExplanationPanel';

const titles:Record<Source,string>={topic:'Тести за темами',random:'Випадкові питання',search:'Пошук запитань',
  mistakes:'Мої помилки',saved:'Закладки',difficult:'100 найпоширеніших помилок',author:'Добірка автошколи'};
const emptyCounts:Record<QuestionFilter,number>={all:0,mistakes:0,new:0,correct:0,saved:0};

export function OfflinePractice({profile,preferences,commit,onProgress,onCategories,history=false}:{
  profile:Unlocked;preferences:Preferences;commit:(data:Vault)=>Promise<void>;onProgress:(value?:TestProgress)=>void;
  onCategories:()=>void;history?:boolean;
}){
  const {data,pack}=profile;
  const [screen,setScreen]=useState<'formats'|'topics'|'setup'|'quiz'|'result'|'adaptive'|'collection'|'search'|'history'>(history?'history':'formats');
  const [source,setSource]=useState<Source>('topic');
  const [topicId,setTopicId]=useState<number>();
  const [collectionTopic,setCollectionTopic]=useState<number|null>(null);
  const [collectionPage,setCollectionPage]=useState(1);
  const [query,setQuery]=useState('');
  const [filter,setFilter]=useState<QuestionFilter>('all');
  const [size,setSize]=useState<TestSize>(preferences.question_count);
  const [search,setSearch]=useState<SearchState>({query:'',match:'words',sort:'relevance',filter:'all',page:1,size:preferences.question_count});
  const [runId,setRunId]=useState<string>();
  const [index,setIndex]=useState(0);
  const [pending,setPending]=useState<number|null>(null);
  const [working,setWorking]=useState(false);
  const [error,setError]=useState('');
  const busy=useRef(false);
  const questions=useMemo(()=>new Map(pack.content.questions.map(question=>[question.id,question])),[pack]);
  const progress=useMemo(()=>offlinePracticeProgress(data,pack),[data,pack]);
  const matches=useCallback((id:number,selection:QuestionFilter)=>{
    const stats=progress.get(id);
    return selection==='all'||(selection==='saved'?!!data.bookmarks[id]?.saved:selection==='new'?!stats?.attempt_count:
      selection==='mistakes'?!!stats?.mistake_count:!!stats?.latest_correct);
  },[progress,data.bookmarks]);
  const selected=useMemo(()=>pack.content.questions.filter(q=>q.categories.some(code=>preferences.categories.includes(code))),
    [pack,preferences.categories]);
  const totals=useMemo(()=>{
    const byTopic=new Map<number,typeof selected>();
    for(const question of selected){
      if(!byTopic.has(question.topic_id))byTopic.set(question.topic_id,[]);
      byTopic.get(question.topic_id)!.push(question);
    }
    function summarize(topic:Topic,list:typeof selected):Topic{
      const counts={...emptyCounts};
      for(const key of Object.keys(counts) as QuestionFilter[])counts[key]=list.filter(q=>matches(q.id,key)).length;
      return {...topic,question_count:list.length,filter_counts:counts,
        answered_unique:list.length-counts.new,correct_unique:list.filter(q=>!!progress.get(q.id)?.correct_count).length,
        correct_answers:list.reduce((sum,q)=>sum+(progress.get(q.id)?.correct_count??0),0),
        incorrect_answers:list.reduce((sum,q)=>sum+(progress.get(q.id)?.mistake_count??0),0),
        current_mistakes:list.filter(q=>progress.get(q.id)?.latest_correct===false).length};
    }
    return {topics:pack.content.topics.flatMap(topic=>byTopic.has(topic.id)?[summarize(topic,byTopic.get(topic.id)!)]:[]),
      random:summarize({id:0,code:'',title:titles.random,question_count:0},selected)};
  },[pack,selected,matches,progress]);
  const chosen=source==='random'?totals.random:totals.topics.find(item=>item.id===topicId);
  const run=data.runs.find(value=>value.id===runId);
  const runQuestions=run?.question_ids.flatMap(id=>{
    const q=questions.get(id);return q?[{...q,bookmarked:data.bookmarks[id]?.saved}]:[];
  })??[];
  const question=runQuestions[index];
  const explanation=question?data.explanations?.[question.id]??[]:[];
  const links=pack.content.links.filter(link=>link.question_id===question?.id);
  const excerpts=pack.content.sections.flatMap(section=>{
    const ids=links.filter(link=>link.section===section.number).map(link=>link.block_id);
    if(!ids.length)return [];
    const label=ids.length===1?section.presentation?.labels[ids[0]]:undefined;
    return [{section:section.number,blocks:localNormativeRules(section.blocks,ids,section.presentation),label}];
  });
  const images=useMedia(pack,[...(question?.images.map(image=>image.url)??[]),...excerpts.flatMap(({blocks})=>
    blocks.flatMap(block=>block.illustrations?.flatMap(image=>image.url?[image.url]:[])??[]))]);
  const answerResults=Object.fromEntries(run?.answers.map((answer):[number,AnswerResult]=>{
    const key=questions.get(answer.question_id)?.correct_ordinal;
    return [answer.question_id,{question_id:answer.question_id,selected_ordinal:answer.ordinal,correct_ordinal:key,
      is_correct:answer.ordinal===key,history_saved:true,answered_at:answer.recorded_at}];
  })??[]);
  const session:Session|undefined=run&&runQuestions.length===run.question_ids.length?{
    topic:pack.content.topics.find(item=>item.id===runQuestions[0]?.topic_id&&run.source==='topic')??
      {id:0,code:'',title:titles[run.source],question_count:runQuestions.length},
    questions:runQuestions,answers:answerResults,size:runQuestions.length,startedAt:Date.parse(run.started_at),index,
    finished:!!run.finished_at,categories:run.categories,runId:run.id,filter:'all',runType:run.source==='random'?'random':run.source==='search'?'search':'standard',
  }:undefined;
  const answerCount=run?.answers.length??0,total=run?.question_ids.length??0;
  useEffect(()=>{
    onProgress(screen==='quiz'?{answered:answerCount,total}:undefined);
    return()=>onProgress();
  },[onProgress,screen,answerCount,total]);

  function show(next:typeof screen){setError('');setScreen(next);window.scrollTo(0,0);}
  async function save<T,>(operation:()=>Promise<T>){
    if(busy.current)return;
    busy.current=true;setWorking(true);setError('');
    try{return await operation();}
    catch(e){setError((e as Error).message);}
    finally{busy.current=false;setWorking(false);}
  }
  function start(kind:Source,ids:number[],count:TestSize){
    if(!ids.length)return;
    void save(async()=>{
      const time=await recordTime(data);
      if(kind==='random')for(let i=ids.length-1;i>0;i--){const j=Math.floor(Math.random()*(i+1));[ids[i],ids[j]]=[ids[j],ids[i]];}
      const next:OfflineRun={id:crypto.randomUUID(),version:data.permit.version,lease:data.lease,expires:data.permit.expires,pack:pack.id,
        source:kind,categories:kind==='difficult'||kind==='author'?[...CATEGORY_CODES]:preferences.categories,
        question_ids:ids.slice(0,questionCount(count,ids.length)),
        started_at:time,finished_at:null,answers:[],confirmed:0,synced:false};
      await commit({...data,active:next.id,maximum:Date.parse(time),runs:[...data.runs,next]});
      setRunId(next.id);setIndex(0);show('quiz');
    });
  }
  function resume(item:OfflineRun){
    if(item.pack!==pack.id){setError('Для цього проходження потрібна попередня версія навчального пакета.');return;}
    setRunId(item.id);const saved=new Set(item.answers.map(a=>a.question_id));
    const first=item.question_ids.findIndex(id=>!saved.has(id));setIndex(first<0?item.question_ids.length-1:first);
    show(item.finished_at?'result':'quiz');
  }
  function answer(ordinal:number){
    if(!run||!question||run.finished_at||answerResults[question.id])return;
    return save(async()=>{
      setPending(ordinal);
      try{
        const time=await recordTime(data);
        if(Date.parse(time)>Date.parse(run.expires))throw new Error('Автономний дозвіл для цього проходження завершився.');
        const id=crypto.randomUUID();
        const next={...run,answers:[...run.answers,{id,question_id:question.id,ordinal,recorded_at:time}]};
        await commit({...data,maximum:Date.parse(time),runs:data.runs.map(other=>other.id===run.id?next:other)});
        return {question_id:question.id,selected_ordinal:ordinal,is_correct:ordinal===question.correct_ordinal,
          correct_ordinal:question.correct_ordinal,history_saved:true};
      }finally{setPending(null);}
    });
  }
  async function finish(){
    if(!run||run.answers.length!==run.question_ids.length)return false;
    return !!await save(async()=>{
      const time=await recordTime(data);
      if(Date.parse(time)>Date.parse(run.expires))throw new Error('Автономний дозвіл для цього проходження завершився.');
      const next={...run,finished_at:run.finished_at??time};
      await commit({...data,active:null,maximum:Date.parse(time),runs:data.runs.map(other=>other.id===run.id?next:other)});return true;
    });
  }
  const sortedSearch=useCallback((spec:SearchSpec,selection:QuestionFilter)=>{
    const needle=spec.query.trim().toLocaleLowerCase('uk');
    const exact=selected.find(q=>q.source_key.toLocaleLowerCase('uk')===needle.replace(/^№\s*/,''));
    return (exact?[exact]:selected.filter(q=>needle&&needle.split(/\s+/).every(word=>
      `${q.source_key} ${q.body} ${q.options.map(o=>o.body).join(' ')}`.toLocaleLowerCase('uk').includes(word)))).filter(q=>matches(q.id,selection));
  },[selected,matches]);
  const searchProvider=useCallback(async(spec:SearchSpec,selection:QuestionFilter,_categories:Preferences['categories'],page:number)=>{
    const found=sortedSearch(spec,selection),pageSize=20;
    return {items:found.slice((page-1)*pageSize,page*pageSize).map(q=>{
      const topic=pack.content.topics.find(item=>item.id===q.topic_id);
      const stats=progress.get(q.id);
      return {id:q.id,source_key:q.source_key,excerpt:q.body.slice(0,260),topic_id:q.topic_id,topic_code:topic?.code??'',
        topic_title:topic?.title??'',attempt_count:stats?.attempt_count??0,mistake_count:stats?.mistake_count??0,
        latest_correct:stats?.latest_correct??null,bookmarked:!!data.bookmarks[q.id]?.saved,matched_in_options:false};
    }),total:found.length,page,page_size:pageSize,total_pages:Math.ceil(found.length/pageSize),ranking_method:'offline_words'};
  },[sortedSearch,pack,progress,data.bookmarks]);
  const personalCollection=useCallback((selection:QuestionFilter,topic:number|null)=>selected.filter(q=>
    (topic===null||q.topic_id===topic)&&matches(q.id,selection)),[selected,matches]);
  const collectionProvider=useCallback(async(selection:QuestionFilter,_categories:readonly CategoryCode[],topic:number|null,page=1)=>{
    const list=personalCollection(selection,topic),pageSize=20;
    return {items:list.slice((page-1)*pageSize,page*pageSize).map(q=>({...q,mistake_count:progress.get(q.id)?.mistake_count})),
      total:list.length,page,page_size:pageSize,total_pages:Math.ceil(list.length/pageSize)};
  },[personalCollection,progress]);
  const difficultyProvider=useCallback(async(_signal?:AbortSignal,collection:'main'|'author'='main'):Promise<DifficultyList>=>{
    const items=pack.content.collections[collection].flatMap((id,index)=>{
      const q=questions.get(id);return q?[{...q,ranking:{position:index+1,learner_profiles:0,first_errors:0,error_percent:null}}]:[];
    });
    return {items,total:items.length,max_questions:100,minimum_profiles:0,source:'reviewed_video_prior_and_local_history',
      method:'smoothed_first_answer_blend_v1',status:items.length?'ready':'insufficient_data',calculated_at:data.permit.issued};
  },[pack,questions,data.permit.issued]);

  const back=()=>show(history?'history':'formats');
  const backButton=<button type="button" className="back-link" onClick={()=>show('formats')}><ArrowLeft size={17}/> Назад</button>;
  if(screen==='quiz'&&session&&question)return <Quiz key={session.runId} session={session} pending={pending} error={error}
    autoAdvance={preferences.auto_advance} soundEnabled={preferences.sound_enabled} onGo={setIndex} onAnswer={answer}
    onFinish={finish} onResults={()=>show('result')} onLeave={back} bookmarkPending={working}
    onBookmark={()=>void save(async()=>{
      const old=data.bookmarks[question.id];
      await commit({...data,bookmarks:{...data.bookmarks,[question.id]:{stamp:old?.stamp??null,revision:old?.revision,saved:!old?.saved,dirty:true}}});
    })}
    offline={{imageSource:url=>images[url],onPause:async()=>true,explanation:excerpts.length||explanation.length?
      <div className="settings-topic-summary">{explanation.map((text,i)=><LearnerText key={i} text={text}/>)}{excerpts.map(({section,blocks,label})=><section key={section}>
        <h3>{label?.title??'Теоретичний матеріал'}</h3>
        {label?.number&&<p className="cabinet-muted">{normativeNumber(label)}</p>}
        <TheoryBlocks sectionNumber={section} blocks={blocks} fontSize={16} reviewExcerpt imageSource={url=>images[url]}/>
      </section>)}</div>:
      <Notice>У цьому пакеті немає пов’язаного правила. Повні пояснення доступні після підключення.</Notice>}}/>;
  if(screen==='result'&&session)return <Results session={session} starting={working} error={error} onBack={back} onTopics={back}/>;
  if(screen==='topics')return <TopicPicker topics={totals.topics} loading={false} error="" onRetry={()=>{}} onBack={back}
    query={query} onQuery={setQuery} onSelect={topic=>{setTopicId(topic.id);setSource('topic');setSize(preferences.question_count);setFilter('all');show('setup');}}/>;
  if(screen==='setup'&&chosen)return <TestSettings topic={chosen} size={size} filter={filter} starting={working} error={error}
    variant={source==='random'?'random':'topic'} onSize={setSize} onFilter={setFilter} onBack={()=>show(source==='random'?'formats':'topics')}
    onStart={()=>start(source,selected.filter(q=>(source==='random'||q.topic_id===chosen.id)&&matches(q.id,filter)).map(q=>q.id),size)}/>;
  if(screen==='search')return <QuestionSearch categories={preferences.categories} state={search} onChange={patch=>setSearch(old=>({...old,...patch}))}
    onBack={back} onChooseCategories={onCategories} provider={searchProvider} starting={working} error={error}
    onStart={(spec,selection,count)=>start('search',sortedSearch(spec,selection).filter(q=>!spec.focusId||spec.focusId===q.id).map(q=>q.id),count)}/>;
  if(screen==='collection'&&(source==='difficult'||source==='author'))return <DifficultQuestions local provider={difficultyProvider}
    collection={source==='author'?'author':'main'} onCollectionChange={collection=>setSource(collection==='main'?'difficult':'author')}
    onBack={back} starting={working} startError={error} onStart={(_,ids)=>start(source,ids,'all')}/>;
  if(screen==='collection'&&(source==='mistakes'||source==='saved'))return <QuestionCollection kind={source}
    categories={preferences.categories} topics={totals.topics} topicId={collectionTopic} page={collectionPage}
    onPage={setCollectionPage} onTopic={topic=>{setCollectionTopic(topic);setCollectionPage(1);}} onBack={back}
    provider={collectionProvider} starting={working} startError={error} onStart={(_,ids)=>
      start(source,ids??personalCollection(source==='mistakes'?'mistakes':'saved',collectionTopic).map(q=>q.id),'all')}
    removeBookmark={id=>commit({...data,bookmarks:{...data.bookmarks,[id]:{stamp:data.bookmarks[id]?.stamp??null,
      revision:data.bookmarks[id]?.revision,saved:false,dirty:true}}})}/>;
  if(screen==='history'){
    const localIds=new Set(data.runs.flatMap(run=>run.serverId?[run.serverId]:[]));
    const server=data.serverHistory?.items.filter(run=>!localIds.has(run.id))??[];
    return <section className="topics-screen"><h1>Історія тестування</h1><p className="lead">Проходження, збережені на цьому телефоні.</p>
    <div className="topic-list">{[...data.runs].reverse().map(item=><button className="topic-row" key={item.id} onClick={()=>resume(item)}>
      <span className="topic-title">{titles[item.source]} · {item.answers.length}/{item.question_ids.length}
        <small>{new Date(item.started_at).toLocaleString('uk-UA')} · {item.finished_at?'Завершено':'Можна продовжити'}</small></span><ChevronRight size={17}/></button>)}</div>
    {!data.runs.length&&<p className="empty-state">На цьому телефоні ще немає проходжень.</p>}
    {!!server.length&&<><h2>Останні результати з акаунта</h2><p className="lead">Знімок з останньої синхронізації. Для розбору результатів потрібен інтернет.</p>
      <div className="topic-list">{server.map(item=><article className="topic-row" key={item.id}>
        <span className="topic-title">{item.title??(item.mode==='exam'?'Іспит':'Тест')} · {item.answered}/{item.total}
          <small>{new Date(item.finished_at).toLocaleString('uk-UA')}</small></span>
      </article>)}</div></>}{error&&<Notice>{error}</Notice>}</section>;
  }
  function openCollection(kind:'mistakes'|'saved'|'difficult'){
    if(kind!=='difficult'&&!preferences.categories.length){onCategories();return;}
    setSource(kind);setCollectionTopic(null);setCollectionPage(1);show('collection');
  }
  if(screen==='adaptive')return <section>{backButton}<h1>Персональне повторення</h1>
    <Notice>Для адаптивної добірки підключіться до інтернету. Свої помилки й закладки можна повторити з цього телефона.</Notice>
    <div className="account-actions">
      <button className="button primary" onClick={()=>openCollection('mistakes')}>Повторити мої помилки</button>
      <button className="button secondary" onClick={()=>openCollection('saved')}>Відкрити закладки</button>
    </div>
  </section>;
  const unfinished=data.runs.find(item=>item.id===data.active&&!item.finished_at&&item.pack===pack.id)??[...data.runs].reverse().find(item=>!item.finished_at&&item.pack===pack.id);
  return <><TestFormats topics={totals.topics} onTopics={()=>preferences.categories.length?show('topics'):onCategories()}
    onRandom={()=>{if(!preferences.categories.length){onCategories();return;}setSource('random');setFilter('all');setSize(preferences.question_count);show('setup');}}
    onSearch={()=>show('search')} onCollection={openCollection} onAdaptive={()=>show('adaptive')}
    onResume={unfinished?()=>resume(unfinished):undefined}/>{error&&<Notice>{error}</Notice>}</>;
}
