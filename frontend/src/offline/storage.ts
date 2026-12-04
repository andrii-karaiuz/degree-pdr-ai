import type { CategoryCode, Question, Topic } from '../types';
import type { RuleBlock, SectionDocument, ReadingState } from '../theory';
import type {Preferences} from '../preferences';
import type { Interaction } from '../learningInteractionBuffer';

export interface OfflineContent {
  questions:(Question & {correct_ordinal:number; categories:CategoryCode[]})[];
  topics:Topic[];
  sections:SectionDocument['section'][];
  links:{question_id:number; block_id:number;section:number}[];
  collections:{main:number[];author:number[]};
  assets:Record<string,string>;
}
export interface Permit {schema:1;owner:string;device:string;version:string;issued:string;expires:string;organizer?:string;offline_revoked_at?:string}
export interface Pack {id:string;content:OfflineContent;bytes:number;updatedAt?:string}
export interface OfflineAnswer {id:string;question_id:number;ordinal:number;recorded_at:string}
export type Source='topic'|'random'|'search'|'mistakes'|'saved'|'difficult'|'author';
export interface OfflineRun {
  id:string; version:string; lease:string; expires:string; pack:string; source:Source; categories:CategoryCode[];
  question_ids:number[]; started_at:string; finished_at:string|null; answers:OfflineAnswer[];
  confirmed:number; synced:boolean; uploaded?:boolean; includedInSnapshot?:number; serverId?:string;
}
export interface ServerHistory {
  items:{id:string;title:string|null;mode:'practice'|'exam';answered:number;total:number;finished_at:string}[];
  has_more:boolean;
}
export interface Bookmark {stamp:string|null; saved:boolean; dirty:boolean; revision?:number; conflict?:boolean}
export type PilotPolicy={version:string;controller:string;retention_days:number;contact?:string;email?:string;document?:string;combined_consent?:true};
export type PilotPhase='baseline'|'followup'|'review';
export type PilotTask={code:string;title:string;position:number;baseline_at:string|null;followup_at:string|null;followup_due:string|null;
  baseline:number[];followup?:number[];review?:{id:string;question_ids:number[];rules:RuleBlock[]}};
export type PilotPackage={protocol:string;claim:string;policy:PilotPolicy;accepted:string|null;questionnaire_saved:boolean;
  questionnaire?:Record<string,string>;behavior_policy:PilotPolicy|null;behavior_grant:string|null;tasks:PilotTask[]};
export type PilotAssessment={topic:string;phase:PilotPhase;started_at:string;finished_at:string|null;
  answers:OfflineAnswer[];events:(Interaction&{event_id:string;observed_at:string})[]};
type PilotDecision={version:string;granted:boolean};
export type PilotOperation={id:string;lease:string;version:string;claim:string;observed_at:string;
  survey?:{questionnaire?:Record<string,string>;consent?:PilotDecision;participation?:PilotDecision;behavior?:PilotDecision};
  assessment?:PilotAssessment;withdraw_behavior?:true;withdrawalVersion?:string;
  receipt?:string;confirmed?:number;conflict?:string;plan?:string};
export type LocalPilot={package:PilotPackage;lease:string;version:string;expires:string;operations:PilotOperation[];behaviorWithdrawn?:boolean};
export type ExamTicket={id:string;category:CategoryCode;questions:number[];ticket:string};
export type ExamStop='completed'|'third_error'|'timeout'|'voluntary';
export type LocalExam={id:string;ticket:ExamTicket;lease:string;version:string;started_at:string;answers:OfflineAnswer[];
  observed_at?:string;reason?:ExamStop;receipt?:string;conflict?:string};
export interface Vault {
  permit:Permit;lease:string;pack:string;anchor:Clock;maximum:number;
  progress:{id:number;attempt_count:number;correct_count:number;mistake_count:number;latest_correct:boolean|null;latest_answered_at:string|null}[];
  bookmarks:Record<number,Bookmark>;
  runs:OfflineRun[];active:string|null;lastSynced?:string;research?:LocalPilot;
  researchTermsPending?:boolean;
  preferences?:Preferences;
  reading?:ReadingState;
  examTickets?:ExamTicket[];
  exams?:LocalExam[];
  explanations?:Record<number,string[]>;
  snapshotRefreshed?:boolean;
  pendingPreferences?:boolean;
  bookmarkVersioned?:boolean;
  serverHistory?:ServerHistory;
}
export interface Clock {boot:number;elapsed:number;free:number}
export interface Locked {salt:string;iv:ArrayBuffer;cipher:ArrayBuffer;failed?:number;retryAt?:number;retryBoot?:number}
export interface ManagedSnapshot { status:'active'|'reserve'|'unavailable'; data?:Vault }
export interface Outbox { permit:Permit;lease:string;runs:OfflineRun[];bookmarks:Vault['bookmarks'];bookmarkVersioned?:boolean;lastSynced?:string;research?:LocalPilot;exams?:LocalExam[] }
type Store='packs'|'media'|'vaults'|'outbox';

interface NativePort {onmessage:((event:MessageEvent<string>)=>void)|null; postMessage:(message:string)=>void}
function nativePort(){return (window as Window & {PdrOfflineNative?:NativePort}).PdrOfflineNative;}
export const androidOfflineAvailable=()=>Boolean(nativePort());
export const activeWifi=()=>native('wifi').then(value=>value==='yes');

let nativeQueue:Promise<unknown>=Promise.resolve();
function native(message:string):Promise<string>{
  const operation=nativeQueue.then(()=>new Promise<string>((resolve,reject)=>{
    const bridge=nativePort();
    if(!bridge){reject(new Error('Оновіть Android System WebView для автономного доступу.'));return;}
    const clear=()=>{clearTimeout(timer);bridge.onmessage=null;};
    const timer=setTimeout(()=>{clear();reject(new Error('Захищене сховище Android не відповідає.'));},12000);
    bridge.onmessage=event=>{clear();event.data==='error'?reject(new Error('Захищене сховище Android недоступне.')):resolve(event.data);};
    bridge.postMessage(message);
  }));
  nativeQueue=operation.catch(()=>undefined);
  return operation;
}

export async function clock():Promise<Clock>{
  const [boot,elapsed,free]=(await native('clock')).split(':').map(Number);
  if(![boot,elapsed,free].every(Number.isFinite)||boot<0||elapsed<0)throw new Error('Неможливо перевірити годинник телефона.');
  return {boot,elapsed,free};
}
export const forgetSession=()=>native('forget-session');
export const openStudyInBrowser=()=>native('open-study-web');
export async function persistAndroidSession(){
  if(import.meta.env.MODE==='android'&&nativePort())await native('persist-session').catch(()=>undefined);
}

export function observedTime(vault:Vault, current:Clock, wall=Date.now()){
  const issued=Date.parse(vault.permit.issued);
  if(current.boot<vault.anchor.boot || current.boot===vault.anchor.boot && current.elapsed<vault.anchor.elapsed){
    throw new Error('Підключіться до сервера для перевірки часу.');
  }
  // A monotonic clock survives a process restart. Across device reboots the
  // wall clock is only a guarded estimate for ordinary, non-study practice.
  const value=current.boot===vault.anchor.boot?issued+current.elapsed-vault.anchor.elapsed:wall;
  if(value+1000<vault.maximum)throw new Error('Час телефона змінився. Підключіться до сервера.');
  return Math.max(value,vault.maximum);
}

let dbPromise:Promise<IDBDatabase>|undefined;
function database(){
  return dbPromise??=new Promise<IDBDatabase>((resolve,reject)=>{
    const open=indexedDB.open('degree-pdr-android-offline',2);
    let abandoned=false;
    open.onupgradeneeded=()=>{for(const name of ['packs','media','vaults','outbox'] as const){
      if(!open.result.objectStoreNames.contains(name))open.result.createObjectStore(name);
    }};
    open.onerror=()=>{if(!abandoned)dbPromise=undefined;reject(open.error);};
    open.onblocked=()=>{
      if(!abandoned)dbPromise=undefined;
      abandoned=true;
      reject(new Error('Закрийте інші вікна застосунку та спробуйте знову.'));
    };
    open.onsuccess=()=>{
      const connection=open.result;
      if(abandoned){connection.close();return;}
      const cached=dbPromise;
      function forget(){if(dbPromise===cached)dbPromise=undefined;}
      connection.onversionchange=()=>{connection.close();forget();};
      connection.onclose=forget;
      resolve(connection);
    };
  });
}

async function openTransaction(stores:Store|Store[],write:boolean){
  const pending=database();
  const connection=await pending;
  const mode=write?'readwrite':'readonly';
  const options=write?{durability:'strict'} as const:undefined;
  try{return connection.transaction(stores,mode,options);}
  catch(error){
    if(!(error instanceof DOMException)||error.name!=='InvalidStateError')throw error;
    if(dbPromise===pending)dbPromise=undefined;
    return (await database()).transaction(stores,mode,options);
  }
}

async function transaction<T>(name:Store,write:boolean,action:(store:IDBObjectStore)=>IDBRequest<T>):Promise<T>{
  const tx=await openTransaction(name,write);
  return new Promise((resolve,reject)=>{
    const request=action(tx.objectStore(name));
    tx.oncomplete=()=>resolve(request.result);
    tx.onabort=()=>reject(tx.error??request.error??new Error('Збереження перервано.'));
  });
}

type EncodedRecord=Omit<Locked,'iv'|'cipher'>&{iv:string;cipher:string};

function toBase64(value:ArrayBuffer){
  const bytes=new Uint8Array(value);
  const chunks:string[]=[];
  for(let i=0;i<bytes.length;i+=32768)chunks.push(String.fromCharCode(...bytes.subarray(i,i+32768)));
  return btoa(chunks.join(''));
}

function encoded(record:Locked):EncodedRecord{
  return {...record,iv:toBase64(record.iv),cipher:toBase64(record.cipher)};
}

async function stored<T>(command:object):Promise<T>{
  return JSON.parse(await native('storage:'+JSON.stringify(command))) as T;
}

async function writeDevice(operation:'save'|'migrate',id:string,vault?:Locked,outbox?:Locked){
  await native('storage:'+JSON.stringify({operation,id,vault:vault&&encoded(vault),outbox:outbox&&encoded(outbox)}));
}

let deviceReady:Promise<boolean>|undefined;
function deviceStorage(){
  return deviceReady??=(async()=>{
    if(!nativePort()||(await native('clock')).split(':')[3]!=='1')return false;
    const ids=await transaction<IDBValidKey[]>('vaults',false,s=>s.getAllKeys());
    for(const key of ids){
      const id=String(key);
      const vault=await transaction<Locked|undefined>('vaults',false,s=>s.get(id));
      const outbox=await transaction<Locked|undefined>('outbox',false,s=>s.get(id));
      if(vault)await writeDevice('migrate',id,vault,outbox);
    }
    return true;
  })().catch(error=>{deviceReady=undefined;throw error;});
}

export const nativeContentEnabled=()=>deviceStorage();

async function localContent(section:'packs'|'media',id:string){
  if(!/^[a-f0-9]{64}$/.test(id))return undefined;
  const response=await fetch(`/offline-local/${section}/${id}`,{cache:'no-store'});
  if(response.status!==404&&!response.ok)throw new Error('Не вдалося відкрити матеріали телефона.');
  return response.ok?response:undefined;
}

export async function loadPack(id:string):Promise<Pack|undefined>{
  if(!await deviceStorage())return transaction<Pack|undefined>('packs',false,s=>s.get(id));
  const response=await localContent('packs',id);
  if(response)return response.json() as Promise<Pack>;
  const old=await transaction<Pack|undefined>('packs',false,s=>s.get(id));
  if(old)await savePack(old);
  return old;
}

export async function savePack(pack:Pack){
  if(await deviceStorage()){
    await native('storage:'+JSON.stringify({operation:'content-pack',id:pack.id,value:JSON.stringify(pack)}));
    return;
  }
  await transaction('packs',true,s=>s.put(pack,pack.id));
}

let mediaIndex:Promise<Set<string>>|undefined;
function availableMedia(){
  return mediaIndex??=stored<string[]>({operation:'content-list'}).then(keys=>new Set(keys))
    .catch(error=>{mediaIndex=undefined;throw error;});
}

export async function hasMedia(hash:string){
  return await deviceStorage()?(await availableMedia()).has(hash):
    Boolean(await transaction('media',false,s=>s.getKey(hash)));
}

export async function loadMedia(hash:string):Promise<Blob|undefined>{
  if(await deviceStorage()&&(await availableMedia()).has(hash)){
    const response=await localContent('media',hash);
    if(response)return response.blob();
    (await availableMedia()).delete(hash);
  }
  return transaction<Blob|undefined>('media',false,s=>s.get(hash));
}

export async function saveMedia(hash:string,blob:Blob,imported=false){
  if(!await deviceStorage()){
    await transaction('media',true,s=>s.put(blob,hash));
    return;
  }
  const type=blob.type.split(';',1)[0].split('/')[1];
  const step=192*1024;
  for(let offset=0;offset<blob.size;offset+=step){
    const value=toBase64(await blob.slice(offset,offset+step).arrayBuffer());
    await native('storage:'+JSON.stringify({operation:'content-write',id:hash,offset,value}));
  }
  await native('storage:'+JSON.stringify({operation:'content-finish',id:hash,type}));
  (await availableMedia()).add(hash);
  if(imported)await transaction('media',true,s=>s.delete(hash));
}

async function readPrivate(id:string,field:'vault'|'outbox',managed=false){
  if(!managed&&!await deviceStorage())return transaction<Locked|undefined>(field==='vault'?'vaults':field,false,s=>s.get(id));
  const record=await stored<EncodedRecord|null>({operation:'read',id,field});
  if(!record)return undefined;
  const decode=(value:string)=>Uint8Array.from(atob(value),c=>c.charCodeAt(0)).buffer;
  return {...record,iv:decode(record.iv),cipher:decode(record.cipher)};
}

export const loadLocked=(id:string,managed=false)=>readPrivate(id,'vault',managed);
export async function saveLocked(id:string,data:Locked,managed=false){
  if(managed||await deviceStorage())await writeDevice('save',id,data);
  else await transaction('vaults',true,s=>s.put(data,id));
}
export const hasProfiles=()=>countProfiles().then(count=>count>0);
export async function countProfiles(){
  return await deviceStorage()?(await stored<string[]>({operation:'list'})).length:transaction<number>('vaults',false,s=>s.count());
}
export async function outboxIds(){
  return await deviceStorage()?stored<string[]>({operation:'list'}):
    transaction<IDBValidKey[]>('outbox',false,s=>s.getAllKeys()).then(keys=>keys.map(String));
}

const bytes=(value:string)=>new TextEncoder().encode(value);
function hex(data:ArrayBuffer|Uint8Array){return Array.from(new Uint8Array(data),b=>b.toString(16).padStart(2,'0')).join('');}
export async function sha(data:BufferSource){return hex(await crypto.subtle.digest('SHA-256',data));}
export function profileKey(alias:string){return sha(bytes(`pdr-offline-v1:${alias.trim().toLowerCase()}`));}
export function newSalt(){return hex(crypto.getRandomValues(new Uint8Array(24)));}

export async function unlockKey(id:string,salt:string,pin:string){
  const imported=await crypto.subtle.importKey('raw',bytes(pin),'PBKDF2',false,['deriveBits']);
  const challenge=await crypto.subtle.deriveBits({name:'PBKDF2',hash:'SHA-256',iterations:250000,salt:bytes(id+salt)},imported,256);
  const secret=await native('key:'+hex(challenge));
  return crypto.subtle.importKey('raw',Uint8Array.from(atob(secret),c=>c.charCodeAt(0)),'AES-GCM',false,['encrypt','decrypt']);
}

let deviceKey:Promise<CryptoKey>|undefined;
function outboxKey(){
  return deviceKey??=(async()=>{
    const secret=await native('key:'+await sha(bytes('pdr-organizer-outbox-v1')));
    return crypto.subtle.importKey('raw',Uint8Array.from(atob(secret),c=>c.charCodeAt(0)),'AES-GCM',false,['encrypt','decrypt']);
  })().catch(error=>{deviceKey=undefined;throw error;});
}

export async function encryptVault(id:string,salt:string,key:CryptoKey,vault:Vault|Outbox|ManagedSnapshot|null):Promise<Locked>{
  const iv=crypto.getRandomValues(new Uint8Array(12));
  const cipher=await crypto.subtle.encrypt({name:'AES-GCM',iv,additionalData:bytes(id)},key,bytes(JSON.stringify(vault)));
  return {salt,iv:iv.buffer,cipher};
}

export async function decryptVault<T=Vault>(id:string,key:CryptoKey,record:Locked):Promise<T>{
  const data=await crypto.subtle.decrypt({name:'AES-GCM',iv:record.iv,additionalData:bytes(id)},key,record.cipher);
  return JSON.parse(new TextDecoder().decode(data)) as T;
}

export async function loadOutbox(id:string,managed=false){
  const record=await readPrivate(id,'outbox',managed);
  return record?decryptVault<Outbox>('outbox:'+id,await outboxKey(),record):undefined;
}

export async function managedIds(){
  if(!nativePort()||(await native('clock')).split(':')[3]!=='1')return [];
  const ids=await stored<string[]>({operation:'managed-list'});
  return Array.isArray(ids)?ids:[];
}

export async function loadManagedPack(id:string):Promise<Pack|undefined>{
  const response=await localContent('packs',id);
  return response?.json();
}

export async function readManaged(id:string){
  const record=await stored<EncodedRecord|null>({operation:'read',id,field:'managed'});
  if(!record)return undefined;
  const decode=(value:string)=>Uint8Array.from(atob(value),c=>c.charCodeAt(0)).buffer;
  return decryptVault<ManagedSnapshot>('managed:'+id,await outboxKey(),{...record,iv:decode(record.iv),cipher:decode(record.cipher)});
}

export async function saveManaged(id:string,value:ManagedSnapshot,vault?:Locked,resetOutbox?:Outbox){
  const managed=await encryptVault('managed:'+id,'',await outboxKey(),value);
  const outbox=resetOutbox&&await encryptVault('outbox:'+id,'',await outboxKey(),resetOutbox);
  await native('storage:'+JSON.stringify({operation:'save',id,managed:encoded(managed),vault:vault&&encoded(vault),outbox:outbox&&encoded(outbox)}));
}

export async function saveOutbox(id:string,data:Outbox){
  const record=await encryptVault('outbox:'+id,'',await outboxKey(),data);
  if(data.permit.organizer||await deviceStorage())await writeDevice('save',id,undefined,record);
  else await transaction('outbox',true,s=>s.put(record,id));
}

export async function savePrivateAndOutbox(id:string,record:Locked,data:Outbox){
  const outbox=await encryptVault('outbox:'+id,'',await outboxKey(),data);
  if(data.permit.organizer||await deviceStorage()){
    await writeDevice('save',id,record,outbox);
    return;
  }
  const tx=await openTransaction(['vaults','outbox'],true);
  await new Promise<void>((resolve,reject)=>{
    tx.objectStore('vaults').put(record,id);
    tx.objectStore('outbox').put(outbox,id);
    tx.oncomplete=()=>resolve();
    tx.onabort=()=>reject(tx.error??new Error('Локальне збереження перервано.'));
  });
}
