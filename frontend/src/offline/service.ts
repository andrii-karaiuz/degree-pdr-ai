import { ApiError, ensureSession, personal, resetAnonymousSession } from '../api';
import { accountCall } from '../accountApi';
import { activeWifi, clock, countProfiles, decryptVault, encryptVault, hasMedia, loadLocked, loadMedia, loadOutbox, loadPack, nativeContentEnabled, newSalt,
  loadManagedPack, managedIds, observedTime, outboxIds, profileKey, readManaged, saveLocked, saveManaged, saveMedia, saveOutbox, savePack,
  savePrivateAndOutbox, sha, unlockKey } from './storage';
import type { ExamTicket, Outbox, Pack, Permit, PilotPackage, Vault } from './storage';
import type {Preferences} from '../preferences';

interface Prepared {
  permit:Permit;lease:string;package:string;content:Pack['content'];progress:Vault['progress'];
  bookmarks:{question_id:number;created_at:string}[];
  bookmark_revisions?:Record<number,number>;
  research?:PilotPackage|null;
  research_terms_pending?:boolean;
  preferences?:Vault['preferences'];
  exams?:ExamTicket[];
  explanations?:Vault['explanations'];
  history?:Vault['serverHistory'];
  asset_sizes?:Record<string,number>;
}
type Snapshot=Pick<Prepared,'progress'|'bookmarks'|'bookmark_revisions'|'preferences'|'history'>;
type ManagedEntry={alias:string;status:'active'|'reserve'|'unavailable';snapshot?:Omit<Prepared,'content'|'package'>};
type DevicePackage=Pick<Prepared,'content'|'package'>&{profiles:ManagedEntry[]};
export type ManagedCredential={alias:string;password:string};
export interface Unlocked { id:string;salt:string;key:CryptoKey;data:Vault;pack:Pack }
export type UpdateProgress=(value:{done:number;total:number;bytes:number;transferBytes?:number;requiredBytes:number})=>void;

function canonical(value:unknown):string {
  if(Array.isArray(value))return '['+value.map(canonical).join(',')+']';
  if(value!==null&&typeof value==='object'){
    const object=value as Record<string,unknown>;
    return '{'+Object.keys(object).sort().map(k=>JSON.stringify(k)+':'+canonical(object[k])).join(',')+'}';
  }
  return JSON.stringify(value);
}

export async function saveVault(unlocked:Unlocked,data:Vault){
  const record=await encryptVault(unlocked.id,unlocked.salt,unlocked.key,data);
  const {permit,lease,runs,bookmarks,bookmarkVersioned,lastSynced,research,exams}=data;
  await savePrivateAndOutbox(unlocked.id,record,{permit,lease,runs,bookmarks,bookmarkVersioned,lastSynced,research,exams});
}

function validInputs(alias:string,pin:string){
  if(!/^[\p{L}\p{N}._-]{3,32}$/u.test(alias.trim())||pin.length<8||pin.length>64){
    throw new Error('Введіть локальний ідентифікатор (3–32 символи) й окремий код доступу (8–64 символи).');
  }
}

async function openLockedProfile(alias:string,pin:string,managed=false){
  validInputs(alias,pin);
  const id=await profileKey(managed?'roster:'+alias:alias);
  const record=await loadLocked(id,managed);
  const current=await clock();
  if(!record)throw new Error('Неправильний ідентифікатор або локальний код.');
  if(record.retryAt&&record.retryBoot!==current.boot){
    await saveLocked(id,{...record,retryBoot:current.boot,retryAt:current.elapsed+30_000},managed);
    throw new Error('Забагато спроб. Зачекайте 30 секунд.');
  }
  if(record.retryAt&&record.retryAt>current.elapsed&&record.retryBoot===current.boot)throw new Error('Забагато спроб. Зачекайте 30 секунд.');
  const key=await unlockKey(id,record.salt,pin);
  let data:Vault|null;
  try{data=await decryptVault<Vault|null>(id,key,record);}catch{
    const failed=(record.failed??0)+1;
    await saveLocked(id,{...record,failed:failed>=5?0:failed,retryAt:failed>=5?current.elapsed+30_000:undefined,retryBoot:current.boot},managed);
    throw new Error('Неправильний ідентифікатор або локальний код.');
  }
  const queue=await loadOutbox(id,managed);
  if(data&&queue&&queue.permit.owner===data.permit.owner&&!beforeOfflineReset(queue.permit,data.permit)){
    const states=new Map(queue.runs.map(r=>[r.id,r]));
    data={...data,lastSynced:queue.lastSynced??data.lastSynced,
      runs:data.runs.map(run=>{
        const state=states.get(run.id);
        return state&&state.confirmed>=run.confirmed?{...run,confirmed:state.confirmed,synced:state.synced,uploaded:state.uploaded,
          serverId:state.serverId??run.serverId}:run;
      }),bookmarks:queue.bookmarks,bookmarkVersioned:queue.bookmarkVersioned??data.bookmarkVersioned,
      research:queue.research??data.research,exams:queue.exams??data.exams};
  }
  return {id,salt:record.salt,key,data};
}

export async function unlock(alias:string,pin:string):Promise<Unlocked>{
  const stored=await openLockedProfile(alias,pin);
  if(!stored.data)throw new Error('Автономний профіль не готовий.');
  const pack=await loadPack(stored.data.pack);
  if(!pack)throw new Error('Матеріали відсутні. Підключіть телефон для підготовки.');
  const unlocked={...stored,data:stored.data,pack};
  await saveVault(unlocked,stored.data);
  return unlocked;
}

async function downloadPack(prepared:Pick<Prepared,'content'|'package'|'asset_sizes'>,issuedAt:Vault['anchor'],report:UpdateProgress,signal:AbortSignal,verifyStored=false){
  const manifest=new TextEncoder().encode(canonical(prepared.content));
  if(await sha(manifest)!==prepared.package){
    throw new Error('Не вдалося перевірити версію навчальних матеріалів.');
  }
  const items=[...new Map(Object.entries(prepared.content.assets).map(([url,hash])=>[hash,url]))];
  const verifiedPack=await loadPack(prepared.package);
  const known=await Promise.all(items.map(async([hash])=>Boolean(await hasMedia(hash))));
  const missing=items.filter((_,index)=>!known[index]);
  const sizes=prepared.asset_sizes;
  const declared=sizes&&items.every(([hash])=>Number.isSafeInteger(sizes[hash])&&sizes[hash]>0)?sizes:undefined;
  let transferBytes=declared?missing.reduce((sum,[hash])=>sum+declared[hash],0):undefined;
  const nativeStorage=await nativeContentEnabled();
  const estimate=nativeStorage?undefined:await navigator.storage?.estimate();
  const available=Math.min(issuedAt.free,(estimate?.quota??Infinity)-(estimate?.usage??0));
  const required=(transferBytes??missing.length*350_000)+manifest.byteLength+32*1024*1024;
  if(available<required)throw new Error(`Недостатньо місця. Для завантаження потрібно орієнтовно ${Math.ceil(required/1048576)} МіБ.`);
  if(!nativeStorage)await navigator.storage?.persist?.();
  let done=0,bytes=0,received=0,cursor=0,stopped=false;
  const progress=()=>report({done,total:items.length,bytes:received,transferBytes,requiredBytes:required});
  progress();
  async function worker(){
    while(!stopped&&cursor<items.length){
      signal.throwIfAborted();
      const index=cursor++;
      const [hash,url]=items[index];
      let blob=known[index]||nativeStorage?await loadMedia(hash):undefined;
      if(blob&&await sha(await blob.arrayBuffer())!==hash)blob=undefined;
      if(!blob){
        if(known[index]&&transferBytes!==undefined&&declared)transferBytes+=declared[hash];
        if(!/^\/api\/(account\/offline\/media|theory\/illustrations)\/[1-9]\d*$/.test(url))throw new Error('Невідома адреса ілюстрації.');
        const response=await offlineMedia(url,signal);
        if(!response.ok)throw new Error('Завантаження ілюстрації перервано. Повторіть, щоб продовжити.');
        blob=await response.blob();
        if(await sha(await blob.arrayBuffer())!==hash)throw new Error('Контрольна сума ілюстрації не збігається.');
        await saveMedia(hash,blob);
        received+=blob.size;
      }else {
        if(!known[index]&&transferBytes!==undefined&&declared)transferBytes-=declared[hash];
        if(nativeStorage&&!known[index])await saveMedia(hash,blob,true);
      }
      done++;bytes+=blob.size;
      if(done%8===0||done===items.length)progress();
    }
  }
  if(!verifiedPack||missing.length||verifyStored){
    const results=await Promise.allSettled(Array.from({length:2},()=>worker().catch(error=>{stopped=true;throw error;})));
    const failed=results.find(result=>result.status==='rejected');
    if(failed?.status==='rejected')throw failed.reason;
  }
  signal.throwIfAborted();
  const pack:Pack=verifiedPack&&!missing.length&&!verifyStored?verifiedPack:{id:prepared.package,content:prepared.content,bytes:bytes+manifest.byteLength,
    updatedAt:new Date().toISOString()};
  if(pack!==verifiedPack)await savePack(pack);
  return pack;
}

async function offlineMedia(url:string,signal:AbortSignal){
  for(let retry=0;;retry++){
    const response=await fetch(url,{credentials:'same-origin',cache:'no-store',signal,
      headers:{'X-PDR-Offline-Media':'1'}});
    const retryAfter=Number(response.headers.get('Retry-After'));
    if(response.status!==503||retryAfter<1||retryAfter>15||retry===4)return response;
    await response.body?.cancel();
    await new Promise<void>((resolve,reject)=>{
      const cancel=()=>{window.clearTimeout(timer);reject(signal.reason);};
      const timer=window.setTimeout(()=>{signal.removeEventListener('abort',cancel);resolve();},
        retryAfter*1000+Math.random()*300);
      if(signal.aborted)cancel();else signal.addEventListener('abort',cancel,{once:true});
    });
  }
}

function beforeOfflineReset(previous:Permit,current:Permit){
  return !!current.offline_revoked_at&&Date.parse(previous.issued)<=Date.parse(current.offline_revoked_at);
}

function snapshotBookmarks(snapshot:Pick<Prepared,'bookmarks'|'bookmark_revisions'>,local?:Vault):Vault['bookmarks']{
  const marks:Vault['bookmarks']=Object.fromEntries(Object.entries(snapshot.bookmark_revisions??{}).map(([id,revision])=>
    [Number(id),{stamp:null,saved:false,dirty:false,revision}]));
  for(const row of snapshot.bookmarks)marks[row.question_id]={
    stamp:row.created_at,saved:true,dirty:false,revision:snapshot.bookmark_revisions?.[row.question_id]};
  for(const [id,mark] of Object.entries(local?.bookmarks??{})){
    const key=Number(id);
    if(mark.dirty||mark.conflict&&marks[key]?.revision===mark.revision)marks[key]=mark;
  }
  return marks;
}

function mergeSnapshot(prepared:Omit<Prepared,'content'|'package'>,pack:string,issuedAt:Vault['anchor'],existing?:Vault):Vault{
  const {permit,lease}=prepared;
  if(existing&&beforeOfflineReset(existing.permit,permit))existing=undefined;
  const prior=existing?.research;
  const hasDraft=prior?.operations.some(o=>o.assessment&&!o.assessment.finished_at);
  const consentChanged=prior&&prepared.research!==undefined&&
    prior.package.behavior_grant!==prepared.research?.behavior_grant;
  const operations=consentChanged?prior.operations.map(o=>o.assessment?{...o,assessment:{...o.assessment,events:[]}}:o):prior?.operations??[];
  const research=prepared.research
    ? hasDraft&&prior
      ? {...prior,operations,behaviorWithdrawn:prior.behaviorWithdrawn||consentChanged}
      : {package:prepared.research,lease,version:permit.version,expires:permit.expires,operations,
        behaviorWithdrawn:prior?.behaviorWithdrawn&&!consentChanged}
    : prepared.research===null&&prior
      ? {...prior,operations,expires:permit.issued,behaviorWithdrawn:true}
      : prior;
  const availableExams=existing?.exams?.some(exam=>!exam.reason)?undefined:prepared.exams;
  return {permit,lease,pack,anchor:issuedAt,maximum:Math.max(Date.parse(permit.issued),existing?.maximum??0),
    progress:existing?.progress??prepared.progress,bookmarks:snapshotBookmarks(prepared,existing),
    bookmarkVersioned:!!prepared.bookmark_revisions||existing?.bookmarkVersioned,
    runs:existing?.runs??[],active:existing?.active??null,lastSynced:existing?.lastSynced,research,
    researchTermsPending:prepared.research_terms_pending,preferences:existing?.preferences??prepared.preferences,
    reading:existing?.reading,explanations:prepared.explanations??existing?.explanations,
    snapshotRefreshed:existing?.snapshotRefreshed,pendingPreferences:existing?.pendingPreferences,
    serverHistory:prepared.history??existing?.serverHistory,
    exams:existing?.exams,examTickets:availableExams??existing?.examTickets};
}

function verifyUpdate(existing:Vault|null|undefined, permit:Permit, pack:string){
  if(permit.schema!==1)throw new Error('Невідома версія автономного дозволу.');
  if(existing&&existing.permit.owner!==permit.owner)throw new Error('Цей локальний ідентифікатор уже належить іншому акаунту.');
  if(existing&&!beforeOfflineReset(existing.permit,permit)&&existing.pack!==pack&&(existing.runs.some(r=>!r.synced)
      ||existing.research?.operations.some(o=>!o.receipt)||existing.exams?.some(e=>!e.receipt))){
    throw new Error('Спочатку синхронізуйте попередню версію проходжень.');
  }
}

export async function prepare(alias:string,pin:string,report:UpdateProgress,signal:AbortSignal):Promise<Unlocked>{
  validInputs(alias,pin);
  const id=await profileKey(alias);
  const existing=await loadLocked(id)?await openLockedProfile(alias,pin):undefined;
  const issuedAt=await clock();
  const prepared=await personal<Prepared>('/api/account/offline/prepare',{method:'POST',signal});
  verifyUpdate(existing?.data,prepared.permit,prepared.package);
  const pack=await downloadPack(prepared,issuedAt,report,signal,!!existing);
  const data=mergeSnapshot(prepared,pack.id,issuedAt,existing?.data??undefined);
  const salt=existing?.salt??newSalt();
  const key=existing?.key??await unlockKey(id,salt,pin);
  const unlocked={id,salt,key,data,pack};
  await saveVault(unlocked,data);
  return unlocked;
}

export async function withDownloadNetwork<T>(wifiOnly:boolean,signal:AbortSignal,download:(signal:AbortSignal)=>Promise<T>){
  if(!wifiOnly)return download(signal);
  const controller=new AbortController();
  const stop=()=>controller.abort(signal.reason);
  const lost=new Error('Завантаження призупинено. Підключіться до Wi-Fi й повторіть, щоб продовжити.');
  let checking=false;
  async function check(){
    if(checking||controller.signal.aborted)return;
    checking=true;
    try{if(!await activeWifi())controller.abort(lost);}
    catch{controller.abort(lost);}
    finally{checking=false;}
  }
  signal.throwIfAborted();
  signal.addEventListener('abort',stop,{once:true});
  const interval=window.setInterval(check,1000);
  try{
    await check();
    controller.signal.throwIfAborted();
    return await download(controller.signal);
  }catch(error){throw controller.signal.aborted?controller.signal.reason:error;}
  finally{clearInterval(interval);signal.removeEventListener('abort',stop);}
}

const roster=Array.from({length:18},(_,i)=>'test'+(i+1));
const rosterKey=(alias:string)=>profileKey('roster:'+alias);

export async function managedDeviceState(){
  const ids=await managedIds();
  const entries=await Promise.all(ids.map(readManaged));
  const data=entries.find(entry=>entry?.data)?.data;
  const pack=data&&await loadManagedPack(data.pack);
  return {profiles:ids.length,active:entries.filter(entry=>entry?.status==='active').length,
    questions:pack?.content.questions.length??0,expires:data?.permit.expires};
}

export async function newManagedCredentials(){
  const existing=new Set(await managedIds());
  const entries=await Promise.all(roster.map(async alias=>({alias,id:await rosterKey(alias)})));
  return entries.filter(({id})=>!existing.has(id)).map(({alias})=>{
    const random=crypto.getRandomValues(new Uint8Array(15));
    const password=btoa(String.fromCharCode(...random)).replaceAll('+','-').replaceAll('/','_');
    return {alias,password};
  });
}

export async function prepareDevice(credentials:ManagedCredential[],report:UpdateProgress,signal:AbortSignal){
  const prepared=await accountCall<DevicePackage>('/offline/organizer/prepare','POST');
  if(prepared.profiles.length!==roster.length||new Set(prepared.profiles.map(entry=>entry.alias)).size!==roster.length||
    prepared.profiles.some(entry=>!roster.includes(entry.alias)))throw new Error('Сервер не повернув повний список профілів.');
  const issuedAt=await clock();
  const pack=await downloadPack(prepared,issuedAt,report,signal);
  const byAlias=new Map(credentials.map(entry=>[entry.alias,entry.password]));
  const known=new Set(await managedIds());
  for(const entry of prepared.profiles){
    signal.throwIfAborted();
    const id=await rosterKey(entry.alias);
    const password=byAlias.get(entry.alias);
    if(!known.has(id)&&!password)throw new Error('Спочатку збережіть нові автономні паролі.');
    const data=entry.snapshot&&mergeSnapshot(entry.snapshot,pack.id,issuedAt);
    const salt=newSalt();
    const vault=!known.has(id)&&password?await encryptVault(id,salt,await unlockKey(id,salt,password),null):undefined;
    const queue=data?.permit.offline_revoked_at&&await loadOutbox(id,true);
    const resetOutbox=data&&queue&&beforeOfflineReset(queue.permit,data.permit)
      ? {permit:data.permit,lease:data.lease,runs:[],bookmarks:data.bookmarks,bookmarkVersioned:data.bookmarkVersioned,research:data.research} : undefined;
    await saveManaged(id,{status:entry.status,data},vault,resetOutbox);
  }
  return managedDeviceState();
}

export async function unlockManaged(login:string,password:string):Promise<Unlocked>{
  const alias=login.trim().toLowerCase();
  if(!roster.includes(alias)||password.length!==20)throw new Error('Неправильний логін або пароль.');
  const stored=await openLockedProfile(alias,password,true);
  const managed=await readManaged(stored.id);
  if(managed?.status==='reserve')throw new Error('Цей акаунт у резерві. Зверніться до організатора.');
  if(managed?.status!=='active'||!managed.data)throw new Error('Цей профіль ще не допущено до автономного дослідження.');
  let data=stored.data??managed.data;
  if(Date.parse(managed.data.permit.issued)>Date.parse(data.permit.issued)){
    verifyUpdate(data,managed.data.permit,managed.data.pack);
    const fresh=managed.data;
    const snapshot={...fresh,bookmarks:Object.entries(fresh.bookmarks).filter(([,b])=>b.saved&&b.stamp).map(([id,b])=>
      ({question_id:Number(id),created_at:b.stamp!})),research:fresh.research?.package??null,
      bookmark_revisions:fresh.bookmarkVersioned?Object.fromEntries(Object.entries(fresh.bookmarks).flatMap(([id,b])=>
        b.revision===undefined?[]:[[id,b.revision]])):undefined,
      research_terms_pending:fresh.researchTermsPending,exams:fresh.examTickets};
    data=mergeSnapshot(snapshot,fresh.pack,fresh.anchor,data);
  }
  await recordTime(data);
  const pack=await loadManagedPack(data.pack);
  if(!pack)throw new Error('Навчальний пакет відсутній. Попросіть організатора оновити пристрій.');
  const profile={...stored,data,pack};
  await saveVault(profile,data);
  return profile;
}

export async function recordTime(data:Vault){
  const time=observedTime(data,await clock());
  if(time>Date.parse(data.permit.expires))throw new Error('Строк автономного доступу завершився. Підключіть телефон і оновіть матеріали.');
  return new Date(time).toISOString();
}

function pendingRuns(data:Outbox){return data.runs.filter(run=>!run.synced&&(!run.uploaded||run.confirmed<run.answers.length||run.finished_at));}

const pendingResearch=(data:Outbox)=>data.research?.operations.filter(o=>!o.receipt&&
  (!o.assessment||o.assessment.finished_at||o.confirmed!==o.assessment.answers.length))??[];
const pendingExams=(data:Outbox)=>data.exams?.filter(e=>e.reason&&!e.receipt)??[];
const pendingCount=(data:Outbox)=>pendingRuns(data).length+Object.values(data.bookmarks).filter(b=>b.dirty).length+
  pendingResearch(data).length+pendingExams(data).length;
export const containsPending=(data:Outbox&{pendingPreferences?:boolean})=>pendingCount(data)>0||!!data.pendingPreferences;

async function sendQueue<T extends Outbox>(initial:T,prefix:string,save:(data:T)=>Promise<void>,progress:()=>void,signal:AbortSignal){
  let data=initial;
  const runs=pendingRuns(data);
  const changes=Object.entries(data.bookmarks).filter(([,b])=>b.dirty);
  let failed=0;
  async function send(work:()=>Promise<void>){
    signal.throwIfAborted();
    try{await work();}catch(error){
      if(error instanceof ApiError&&[403,409,422].includes(error.status))failed++;
      else throw error;
    }
    progress();
  }
  for(const run of runs){
    await send(async()=>{
      const {id,lease,version,source,categories,question_ids,started_at,finished_at,answers}=run;
      const ack=await accountCall<{id:string;answers:string[];finished:boolean;received_at:string;server_run?:string}>(prefix+'/run','POST',
        {id,lease,version,source,categories,question_ids,started_at,finished_at,answers});
      if(ack.id!==id || ack.finished!==Boolean(finished_at)||ack.answers.join(',')!==answers.map(a=>a.id).join(','))throw new Error('Сервер не підтвердив усі відповіді.');
      const next={...data,lastSynced:ack.received_at,runs:data.runs.map(r=>r.id===id?{...r,confirmed:answers.length,
        synced:ack.finished,uploaded:true,serverId:ack.server_run??r.serverId}:r)};
      await save(next);data=next;
    });
  }
  for(const [id,bookmark] of changes){
    await send(async()=>{
      const revision=bookmark.revision??(data.bookmarkVersioned&&bookmark.stamp===null?0:undefined);
      const ack=await accountCall<{stamp:string|null;revision?:number;conflict?:boolean}>(prefix+'/bookmark','POST',{
        version:data.permit.version,lease:data.lease,question_id:Number(id),expected:bookmark.stamp,saved:bookmark.saved,
        ...(revision===undefined?{}:{expected_revision:revision}),
      });
      if(!ack.conflict&&Boolean(ack.stamp)!==bookmark.saved)throw new ApiError('Сервер не підтвердив стан закладки.',409);
      const saved={stamp:ack.stamp,revision:ack.revision,saved:!!ack.stamp,dirty:false,conflict:ack.conflict};
      const next={...data,lastSynced:new Date().toISOString(),bookmarks:{...data.bookmarks,[id]:saved}};
      await save(next);data=next;
    });
  }
  const research=data.research;
  const operations=pendingResearch(data);
  let requiresReview=false;
  for(const operation of [...operations.filter(o=>o.survey||o.withdraw_behavior),...operations.filter(o=>o.assessment)]){
    if(requiresReview&&operation.assessment){progress();continue;}
    await send(async()=>{
      const {id,lease,version,claim,observed_at,survey,assessment,withdraw_behavior}=operation;
      const body={id,lease,version,claim,observed_at,survey,assessment,withdraw_behavior};
      let updated=operation;
      let receivedAt:string|undefined;
      try{
        const ack=await accountCall<{id:string;saved:boolean;received_at:string}>(prefix+'/research','POST',body);
        if(ack.id!==operation.id||ack.saved!==Boolean(!body.assessment||body.assessment.finished_at))throw new Error('Сервер не підтвердив дослідницьку операцію.');
        updated={...operation,receipt:ack.saved?ack.received_at:undefined,confirmed:body.assessment?.answers.length,conflict:undefined};
        receivedAt=ack.received_at;
      }catch(error){
        if(!(error instanceof ApiError)||![403,409,422].includes(error.status))throw error;
        updated={...operation,conflict:error.message};
        failed++;requiresReview ||= !operation.withdraw_behavior;
      }
      const next={...data,lastSynced:receivedAt??data.lastSynced,research:{...research!,
        operations:data.research!.operations.map(o=>o.id===updated.id?updated:o)}};
      await save(next);data=next;
    });
  }
  for(const exam of pendingExams(data)){
    await send(async()=>{
      const {id,ticket,version,lease,started_at,observed_at,answers,reason}=exam;
      let receivedAt:string|undefined;
      let conflict:string|undefined;
      try{
        const ack=await accountCall<{id:string;saved:boolean;received_at:string}>(prefix+'/exam','POST',
          {id,ticket:ticket.ticket,version,lease,started_at,observed_at,answers,reason});
        if(!ack.saved||ack.id!==id)throw new Error('Сервер не підтвердив результат іспиту.');
        receivedAt=ack.received_at;
      }catch(error){
        if(!(error instanceof ApiError)||![403,409,422].includes(error.status))throw error;
        conflict=error.message;failed++;
      }
      const next={...data,lastSynced:receivedAt??data.lastSynced,exams:data.exams!.map(e=>e.id===id?{...e,receipt:receivedAt,conflict}:e)};
      await save(next);data=next;
    });
  }
  return {data,failed};
}

export function withSnapshot(data:Vault,snapshot:Snapshot,known:Vault):Vault{
  const bookmarks=snapshotBookmarks(snapshot,data);
  for(const [id,bookmark] of Object.entries(data.bookmarks)){
    if(bookmark.dirty||bookmark!==known.bookmarks[Number(id)])bookmarks[Number(id)]=bookmark;
  }
  const confirmed=new Map(known.runs.map(run=>[run.id,run.confirmed]));
  return {...data,progress:snapshot.progress,bookmarks,bookmarkVersioned:!!snapshot.bookmark_revisions||data.bookmarkVersioned,
    snapshotRefreshed:true,serverHistory:snapshot.history??data.serverHistory,
    runs:data.runs.map(run=>({...run,includedInSnapshot:confirmed.get(run.id)??0})),
    preferences:data.pendingPreferences?data.preferences:snapshot.preferences??data.preferences};
}

// Sync works on an immutable snapshot. Merge server receipts into the current
// vault so a late response cannot replace answers or bookmark edits.
export function mergeSyncUpdate(current:Vault,before:Vault,next:Vault):Vault{
  const byId=new Map(next.runs.map(run=>[run.id,run]));
  const exams=new Map(next.exams?.map(exam=>[exam.id,exam]));
  const bookmarks={...current.bookmarks};
  for(const id of new Set([...Object.keys(before.bookmarks),...Object.keys(next.bookmarks)])){
    const key=Number(id), previous=before.bookmarks[key], confirmed=next.bookmarks[key], local=bookmarks[key];
    if(previous===confirmed)continue;
    if(local===previous){
      if(confirmed)bookmarks[key]=confirmed;else delete bookmarks[key];
    }else if(local?.dirty&&previous?.dirty&&confirmed&&!confirmed.dirty&&!confirmed.conflict){
      bookmarks[key]={...local,stamp:confirmed.stamp,revision:confirmed.revision,dirty:local.saved!==confirmed.saved};
    }
  }
  return {...current,bookmarks,lastSynced:next.lastSynced??current.lastSynced,
    bookmarkVersioned:next.bookmarkVersioned??current.bookmarkVersioned,
    progress:next.progress===before.progress?current.progress:next.progress,
    serverHistory:next.serverHistory===before.serverHistory?current.serverHistory:next.serverHistory,
    snapshotRefreshed:next.snapshotRefreshed??current.snapshotRefreshed,
    runs:current.runs.map(run=>{
      const saved=byId.get(run.id);
      return !saved?run:{...run,confirmed:Math.max(run.confirmed,saved.confirmed),uploaded:run.uploaded||saved.uploaded,
        synced:run.synced||saved.synced&&saved.finished_at===run.finished_at,
        includedInSnapshot:saved.includedInSnapshot??run.includedInSnapshot,serverId:saved.serverId??run.serverId};
    }),
    preferences:current.preferences===before.preferences?next.preferences:
      current.pendingPreferences&&current.preferences&&before.pendingPreferences&&!next.pendingPreferences&&next.preferences?
        {...current.preferences,revision:next.preferences.revision}:current.preferences,
    pendingPreferences:current.preferences===before.preferences?next.pendingPreferences:current.pendingPreferences,
    research:next.research===before.research?current.research:next.research,
    exams:current.exams?.map(exam=>{
      const saved=exams.get(exam.id);
      return saved?.receipt||saved?.conflict?{...exam,receipt:saved.receipt??exam.receipt,conflict:saved.conflict}:exam;
    })};
}

export async function synchronize(profile:Unlocked, progress:(done:number,total:number)=>void,signal:AbortSignal,
  persist?:(before:Vault,next:Vault)=>Promise<void>){
  resetAnonymousSession();
  const {account}=await ensureSession();
  if(!account?.authenticated||account.id!==profile.data.permit.owner)throw new Error('Для синхронізації увійдіть на сервер під цим самим акаунтом.');
  const pending=profile.data.pendingPreferences?profile.data.preferences:undefined;
  const total=pendingCount(profile.data)+Number(Boolean(pending));
  let done=0;progress(done,total);
  async function save(data:Vault){
    if(persist)await persist(profile.data,data);else await saveVault(profile,data);
    profile.data=data;
  }
  const result=await sendQueue(profile.data,'/offline/sync',save,()=>progress(++done,total),signal);
  if(result.failed)throw new Error(`Операцій, які потребують перевірки · ${result.failed}. Дані залишились у захищеній черзі.`);
  signal.throwIfAborted();
  if(pending){
    const {lease,permit}=profile.data;
    const {revision,initialized:_,...values}=pending;
    const preferences=await accountCall<Preferences>('/offline/sync/preferences','POST',{
      lease,version:permit.version,preferences:{...values,expected_revision:revision},
    });
    await save({...profile.data,preferences,pendingPreferences:false});
    progress(++done,total);
  }
  try{
    const snapshot=await accountCall<Snapshot&{owner:string}>('/offline/snapshot');
    if(snapshot.owner!==profile.data.permit.owner)throw new Error('Для синхронізації увійдіть під своїм акаунтом.');
    await save(withSnapshot(profile.data,snapshot,profile.data));
  }catch(error){
    // Already deployed USB servers may still expose the original push-only contract.
    if(!(error instanceof ApiError)||error.status!==404)throw error;
  }
  return profile.data;
}

async function organizerQueues(){
  await accountCall('/offline/organizer/authorize','POST');
  const ids=await outboxIds();
  const entries=await Promise.all(ids.map(async id=>({id,queue:await loadOutbox(id)})));
  return entries.flatMap(({id,queue})=>queue?[{id,queue}]:[]);
}

export async function organizerStatus(){
  const queues=await organizerQueues();
  const runs=queues.flatMap(({queue})=>pendingRuns(queue));
  const research=queues.flatMap(({queue})=>pendingResearch(queue));
  const last=queues.map(({queue})=>queue.lastSynced??'').sort().at(-1);
  return {profiles:await countProfiles(),runs:runs.length,answers:runs.reduce((sum,run)=>sum+run.answers.length-run.confirmed,0),
    research:research.length,events:research.reduce((sum,o)=>sum+(o.assessment?.events.length??0),0),
    exams:queues.reduce((sum,{queue})=>sum+pendingExams(queue).length,0),
    bookmarks:queues.reduce((sum,{queue})=>sum+Object.values(queue.bookmarks).filter(b=>b.dirty).length,0),last};
}

export async function synchronizeDevice(progress:(done:number,total:number)=>void,signal:AbortSignal){
  const queues=await organizerQueues();
  const total=queues.reduce((sum,{queue})=>sum+pendingCount(queue),0);
  let done=0,failed=0;progress(done,total);
  for(const {id,queue} of queues){
    const result=await sendQueue(queue,'/offline/organizer',data=>saveOutbox(id,data),()=>progress(++done,total),signal);
    failed+=result.failed;
  }
  return failed;
}
