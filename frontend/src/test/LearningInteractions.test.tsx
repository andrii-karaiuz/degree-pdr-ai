import { afterEach, expect, it, vi } from 'vitest';
import { QuestionInteractionClock } from '../hooks/useSessionInteractions';
import { discardLearningBuffer, LearningInteractionBuffer } from '../learningInteractionBuffer';
import { ApiError, personal } from '../api';

vi.mock('../api',()=>({
  ApiError:class extends Error {constructor(message:string,public status=0){super(message);}},
  personal:vi.fn(),
}));
const active={foreground:true,answered:false,blocked:false,explanation:false,zoom:false};
afterEach(()=>{discardLearningBuffer();vi.resetAllMocks();vi.useRealTimers();});

it('records active time apart from the background, zoom, pending write, and explanation',()=>{
  const clock=new QuestionInteractionClock(0,active);
  expect(clock.drain(12000)).toEqual({wall_ms:12000,active_ms:12000});
  clock.update(12000,{...active,foreground:false});
  clock.update(17000,{...active,zoom:true},true);
  clock.update(18500,{...active,blocked:true});
  clock.update(20000,{...active,answered:true,explanation:true});
  expect(clock.drain(23000)).toEqual({wall_ms:6500,active_ms:0,image_ms:1500,explanation_ms:3000});
  expect(clock.drain(23000)).toBeNull();
});

it('stops after inactivity and excludes a suspended clock gap',()=>{
  const clock=new QuestionInteractionClock(0,active);
  for(let time=12000;time<=60000;time+=12000)expect(clock.drain(time)?.active_ms).toBe(12000);
  expect(clock.drain(72000)).toBeNull();
  clock.update(72000,active,true);
  expect(clock.drain(74000)?.active_ms).toBe(2000);
  expect(clock.drain(190000)).toBeNull();
});

it('keeps aggregate option transitions and dwell only',()=>{
  const clock=new QuestionInteractionClock(0,active);
  clock.point(100,1);clock.point(600,null);clock.point(800,2);clock.point(1300,null);clock.point(1400,1);
  expect(clock.drain(1500)).toEqual({wall_ms:1500,active_ms:1500,hovers:3,switches:2,hover_returns:1,hover_ms:1100});
});

it('retries an identical buffer across reload, then clears it on a rejected grant',async()=>{
  vi.useFakeTimers();
  const now=Date.now(),date=new Date(now).toISOString();
  const first=new LearningInteractionBuffer('learner',date,date,now);
  first.record({kind:'view',run_id:'run',question_id:1,mouse_supported:false});
  vi.mocked(personal).mockRejectedValueOnce(new ApiError('offline'));
  await first.flush();
  expect(first.status()).toBe('waiting');
  const before=vi.mocked(personal).mock.calls[0][1]?.body;
  first.stop(false);
  const next=new LearningInteractionBuffer('learner',date,date,now);
  vi.mocked(personal).mockRejectedValueOnce(new ApiError('withdrawn',403));
  await next.flush();
  expect(vi.mocked(personal).mock.calls[1][1]?.body).toBe(before);
  expect(next.available()).toBe(false);
  expect(Object.keys(localStorage).filter(key=>key.startsWith('pdr:learning-events:'))).toHaveLength(0);
});

it('adopts a queued legacy event without changing its UUID or measurement version',async()=>{
  vi.useFakeTimers();
  const now=Date.now(),date=new Date(now).toISOString();
  const event={kind:'explanation',run_id:'run',question_id:1,event_id:'legacy-id',observed_at:date};
  const key='pdr:learning-events:v1:learner:'+date+':'+event.event_id;
  const updated=key.replace(':v1:',':v2:');
  localStorage.setItem(key,JSON.stringify({event,queuedAt:now}));
  const buffer=new LearningInteractionBuffer('learner',date,date,now);
  vi.mocked(personal).mockRejectedValueOnce(new ApiError('offline'));
  await buffer.flush();
  expect(localStorage.getItem(key)).toBeNull();
  expect(JSON.parse(localStorage.getItem(updated)!).event).toEqual(event);
  buffer.record({kind:'explanation',run_id:'run',question_id:1});
  vi.mocked(personal).mockImplementationOnce(async (_path,options)=>{
    const {events}=JSON.parse(String(options?.body));
    expect(events).toHaveLength(2);
    expect(events.find((entry:{event_id:string})=>entry.event_id===event.event_id)).toEqual(event);
    expect(events.find((entry:{event_id:string})=>entry.event_id!==event.event_id)).toMatchObject({telemetry_version:2});
    return {accepted:events.map((entry:{event_id:string})=>entry.event_id)};
  });
  await buffer.flush();
  expect(localStorage.getItem(updated)).toBeNull();
  buffer.stop(false);
});
