import {describe, expect, it, vi} from 'vitest';
import {mergeSyncUpdate, withSnapshot, withDownloadNetwork} from '../offline/service';
import {offlinePracticeProgress} from '../offline/progress';
import type {Pack,Vault} from '../offline/storage';

const date='2026-12-01T10:00:00Z';
const first={id:'a',question_id:1,ordinal:1,recorded_at:date};
const second={id:'b',question_id:2,ordinal:2,recorded_at:date};
const vault=():Vault=>({
  permit:{schema:1,owner:'owner',device:'device',version:'bank',issued:date,expires:date},
  lease:'lease',pack:'pack',anchor:{boot:0,elapsed:0,free:0},maximum:0,
  progress:[],bookmarks:{1:{saved:true,dirty:true,stamp:null}},active:'run',
  runs:[{id:'run',lease:'lease',version:'bank',pack:'pack',expires:date,source:'random',categories:['B'],
    question_ids:[1,2],started_at:date,finished_at:null,answers:[first],confirmed:0,synced:false}],
});

describe('Offline synchronization receipts',()=>{
  it('preserves a later answer and bookmark removal while an earlier request is in flight',()=>{
    const before=vault();
    const next={...before,runs:[{...before.runs[0],confirmed:1,uploaded:true}],
      bookmarks:{1:{dirty:false,saved:true,stamp:date}}};
    const current={...before,runs:[{...before.runs[0],answers:[first,second]}],
      bookmarks:{1:{dirty:true,saved:false,stamp:null}}};
    const merged=mergeSyncUpdate(current,before,next);
    expect(merged.runs[0]).toMatchObject({answers:[first,second],confirmed:1,synced:false});
    expect(merged.bookmarks[1]).toEqual({dirty:true,saved:false,stamp:date});
  });

  it('includes the server baseline once and overlays only local answers beyond its receipt',()=>{
    const before=vault();
    const data={...before,runs:[{...before.runs[0],answers:[first,second],confirmed:1}]};
    const baseline={id:1,attempt_count:1,correct_count:1,mistake_count:0,latest_correct:true,latest_answered_at:date};
    const snapshot=withSnapshot(data,{progress:[baseline],bookmarks:[]},data);
    const pack={content:{questions:[{id:1,correct_ordinal:1},{id:2,correct_ordinal:1}]}} as Pack;
    expect(offlinePracticeProgress(snapshot,pack).get(1)).toEqual(baseline);
    expect(offlinePracticeProgress(snapshot,pack).get(2)).toMatchObject({attempt_count:1,mistake_count:1});
  });

  it('keeps a server deletion revision and does not rebase a late local save over a conflict',()=>{
    const before=vault();
    const deleted={stamp:null,saved:false,dirty:false,revision:42,conflict:true};
    const acknowledged={...before,bookmarks:{1:deleted}};
    const merged=mergeSyncUpdate(before,before,acknowledged);
    const snapshot=withSnapshot(merged,{progress:[],bookmarks:[],bookmark_revisions:{1:42,2:43}},merged);
    expect(snapshot.bookmarks).toEqual({1:deleted,2:{stamp:null,saved:false,dirty:false,revision:43}});
    expect(snapshot.bookmarkVersioned).toBe(true);
    const current={...before,bookmarks:{1:{...before.bookmarks[1],revision:0}}};
    expect(mergeSyncUpdate(current,before,acknowledged).bookmarks[1]).toEqual(current.bookmarks[1]);
  });

  it('does not request a package on mobile data when Wi-Fi only is selected',async()=>{
    const bridge={
      onmessage:null as ((event:{data:string})=>void)|null,
      postMessage(message:string){queueMicrotask(()=>bridge.onmessage?.({data:message==='wifi'?'no':'error'}));},
    };
    Object.defineProperty(window,'PdrOfflineNative',{value:bridge,configurable:true});
    try{
      const download=vi.fn(async()=>true);
      await expect(withDownloadNetwork(true,new AbortController().signal,download)).rejects.toThrow('Wi-Fi');
      expect(download).not.toHaveBeenCalled();
    }finally{Reflect.deleteProperty(window,'PdrOfflineNative');}
  });
});
