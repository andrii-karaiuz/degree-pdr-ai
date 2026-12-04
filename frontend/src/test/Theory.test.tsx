import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { TheoryPage } from '../components/TheoryPage';
import { duration, ruleLink, youtubeEmbed } from '../theory';
const revision={id:1,edition_date:'2026-10-14',source_url:'https://zakon.rada.gov.ua/laws/show/1306-2001-п'};
// Synthetic fixtures validate UI transport only; they are never imported as law.
const block={id:21,locator:'synthetic-n1',number:'1.1',body:'1.1. Synthetic test content only.',kind:'clause',group_code:null,source_anchor:'synthetic-n1',cells:null,position:1};
const section={id:11,number:1,title:'Synthetic section',groups:[],blocks:[block],videos:[]};
const lecture={id:31,youtube_id:'C2BBKodAOFw',title:'Synthetic lecture fixture',description:'',duration_seconds:120,thumbnail_url:'https://i.ytimg.com/vi/C2BBKodAOFw/hqdefault.jpg',embedding_status:'unknown',mapping_status:'declared_title',mappings:[{section_number:1,section_title:'Synthetic section',group_code:'',status:'declared_title'}],segments:[]};
let bookmarks:unknown[]=[];let font=18;
const ok=(value:unknown)=>Promise.resolve({ok:true,status:200,json:()=>Promise.resolve(value)} as Response);
beforeEach(()=>{
  history.replaceState({},'','/#theory');bookmarks=[];font=18;
  Element.prototype.scrollIntoView=vi.fn();
  vi.stubGlobal('IntersectionObserver',class{observe(){}disconnect(){}unobserve(){}});
  vi.stubGlobal('fetch',vi.fn((path:string,init?:RequestInit)=>{
    if(path==='/api/session')return ok({csrf_token:'synthetic'});
    if(path==='/api/theory')return ok({revision,sections:[section]});
    if(path==='/api/theory/state')return ok({bookmarks,progress:null,font_size:font});
    if(path==='/api/theory/videos')return ok([lecture]);
    if(path.startsWith('/api/theory/videos/'))return ok(lecture);
    if(path.startsWith('/api/theory/sections/'))return ok({revision,section});
    if(path.startsWith('/api/theory/search?'))return ok({items:[{...block,excerpt:block.body,section_number:1,section_title:section.title}],total:1,page:1,page_size:20});
    if(path==='/api/theory/font'){font=JSON.parse(init!.body as string).font_size;return ok({font_size:font});}
    if(path==='/api/theory/bookmarks/21'){bookmarks=init?.method==='PUT'?[{...block,excerpt:block.body,section_number:1,section_title:section.title}]:[];return ok({saved:bookmarks.length>0});}
    if(path==='/api/theory/progress')return ok({saved:true});
    throw Error(`Unexpected test path ${path}`);
  }));
});
afterEach(()=>{vi.useRealTimers();history.replaceState({},'','/');vi.unstubAllGlobals();});
describe('Theory screens',()=>{
  it.each([1,12,33,34])('returns to section %s heading and repeats the scroll on an unchanged route',async number=>{
    const original=vi.mocked(fetch).getMockImplementation()!;
    vi.mocked(fetch).mockImplementation((url,init)=>String(url)===`/api/theory/sections/${number}`
      ?ok({revision,section:{...section,number}}):original(url,init));
    history.replaceState({},'',ruleLink(number,block.locator));
    render(<TheoryPage/>);
    const heading=await screen.findByRole('heading',{level:1,name:`${number}. Synthetic section`});
    await waitFor(()=>expect(Element.prototype.scrollIntoView).toHaveBeenCalled());
    const scroll=vi.mocked(Element.prototype.scrollIntoView);
    scroll.mockClear();
    const top=screen.getByRole('link',{name:'На початок розділу'});
    expect(top).toHaveAttribute('href',`#theory/section/${number}`);
    fireEvent.click(top);
    await waitFor(()=>expect(scroll.mock.instances.at(-1)).toBe(heading));
    expect(location.hash).toBe(`#theory/section/${number}`);
    expect(heading).toHaveFocus();
    const historyLength=history.length;
    scroll.mockClear();
    fireEvent.click(top);
    await waitFor(()=>expect(scroll.mock.instances.at(-1)).toBe(heading));
    expect(location.hash).toBe(`#theory/section/${number}`);
    expect(history.length).toBe(historyLength);
    expect(vi.mocked(fetch).mock.calls.filter(([url])=>url===`/api/theory/sections/${number}`)).toHaveLength(1);
  });
  it('records only observed reading, flushes once on exit and does not write on the theory home',async()=>{
    vi.useFakeTimers();
    let callback:IntersectionObserverCallback|undefined;
    const observe=vi.fn();
    vi.stubGlobal('IntersectionObserver',class{
      constructor(cb:IntersectionObserverCallback){callback=cb;}
      observe=observe;disconnect(){}unobserve(){}
    });
    await act(async()=>{render(<TheoryPage/>);});
    await act(async()=>{await vi.advanceTimersByTimeAsync(1500);});
    const writes=()=>vi.mocked(fetch).mock.calls.filter(([url])=>url==='/api/theory/progress');
    expect(writes()).toHaveLength(0);
    fireEvent.click(screen.getByRole('button',{name:/Читати ПДР/}));
    await act(async()=>{fireEvent.click(screen.getByRole('button',{name:/Synthetic section/}));});
    await act(async()=>{await vi.advanceTimersByTimeAsync(600);});
    expect(observe).toHaveBeenCalled();expect(writes()).toHaveLength(0);
    const target=document.querySelector<HTMLElement>('[data-block-id="21"]')!;
    act(()=>callback!([{target,isIntersecting:true,boundingClientRect:{top:120}} as unknown as IntersectionObserverEntry],{} as IntersectionObserver));
    // Leaving before the debounce must save the observed block exactly once.
    await act(async()=>{fireEvent.click(screen.getByRole('button',{name:'Назад'}));});
    await act(async()=>{await vi.advanceTimersByTimeAsync(1500);});
    expect(writes()).toHaveLength(1);
    expect(JSON.parse(writes()[0][1]!.body as string)).toEqual({block_id:21});
    expect(writes()[0][1]?.headers).toMatchObject({'X-CSRF-Token':'synthetic'});
  });
  it('serializes progress writes so a delayed earlier response cannot replace the latest position',async()=>{
    vi.useFakeTimers();
    const second={...block,id:22,locator:'synthetic-n2',number:'1.2',body:'Synthetic second test block.'};
    let callback:IntersectionObserverCallback|undefined;
    let release:((r:Response)=>void)|undefined;
    vi.stubGlobal('IntersectionObserver',class{constructor(cb:IntersectionObserverCallback){callback=cb;}observe(){}disconnect(){}unobserve(){}});
    const original=vi.mocked(fetch).getMockImplementation()!;
    const saved:number[]=[];
    vi.mocked(fetch).mockImplementation((url,init)=>{
      if(String(url).startsWith('/api/theory/sections/'))return ok({revision,section:{...section,blocks:[block,second]}});
      if(url==='/api/theory/progress'){
        saved.push(JSON.parse(init!.body as string).block_id);
        if(saved.length===1)return new Promise<Response>(resolve=>{release=resolve;});
      }
      return original(url,init);
    });
    history.replaceState({},'',ruleLink(1,block.locator));
    await act(async()=>{render(<TheoryPage/>);});
    await act(async()=>{await vi.advanceTimersByTimeAsync(600);});
    const visible=(id:number)=>callback!([{target:document.querySelector(`[data-block-id="${id}"]`)!,isIntersecting:true,boundingClientRect:{top:120}} as unknown as IntersectionObserverEntry],{} as IntersectionObserver);
    act(()=>visible(21));await act(async()=>{await vi.advanceTimersByTimeAsync(650);});
    expect(saved).toEqual([21]);
    act(()=>visible(22));await act(async()=>{await vi.advanceTimersByTimeAsync(650);});
    expect(saved).toEqual([21]);
    await act(async()=>{release!({ok:true,status:200,json:async()=>({saved:true})} as Response);});
    expect(saved).toEqual([21,22]);
  });
  it('opens reading and a separate section, saves a bookmark and server font preference',async()=>{
    render(<TheoryPage/>);fireEvent.click(await screen.findByRole('button',{name:/Читати ПДР/}));
    fireEvent.click(await screen.findByRole('button',{name:/Synthetic section/}));
    await screen.findByText(block.body);expect(document.querySelector('[data-screen="theory-section"]')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button',{name:'Зберегти пункт synthetic-n1'}));
    expect(await screen.findByRole('button',{name:'Прибрати закладку synthetic-n1'})).toHaveAttribute('aria-pressed','true');
    fireEvent.change(screen.getByRole('combobox',{name:'Розмір шрифту'}),{target:{value:'24'}});
    await waitFor(()=>expect(screen.getByRole('combobox')).toHaveValue('24'));
    const write=vi.mocked(fetch).mock.calls.find(([u])=>u==='/api/theory/font')!;expect(write[1]?.headers).toMatchObject({'X-CSRF-Token':'synthetic'});
    expect(document.querySelector('.theory-blocks')).toHaveStyle({fontSize:'24px'});
  });
  it('searches and follows an exact point link without inventing text',async()=>{
    render(<TheoryPage/>);fireEvent.click(await screen.findByRole('button',{name:/Читати ПДР/}));
    fireEvent.change(screen.getByRole('textbox',{name:'Пошук у ПДР'}),{target:{value:'1.1'}});
    fireEvent.click(await screen.findByRole('button',{name:/Synthetic test content only/}));
    await screen.findByText(block.body);expect(location.hash).toBe(ruleLink(1,block.locator));
    await waitFor(()=>expect(Element.prototype.scrollIntoView).toHaveBeenCalled());
  });
  it('shows a real iframe URL and external fallback while keeping unverified timestamps absent',async()=>{
    render(<TheoryPage/>);fireEvent.click(await screen.findByRole('button',{name:/Відеолекції ПДР/}));
    fireEvent.click(await screen.findByRole('button',{name:/Synthetic lecture fixture/}));
    const iframe=await screen.findByTitle(lecture.title);expect(iframe).toHaveAttribute('src',youtubeEmbed(lecture.youtube_id,0));
    expect(screen.getByRole('link',{name:/Відкрити на YouTube/})).toHaveAttribute('href',`https://www.youtube.com/watch?v=${lecture.youtube_id}&t=0s`);
    expect(screen.queryByRole('heading',{name:'Перевірені фрагменти'})).not.toBeInTheDocument();
    expect(screen.queryByText('Автор не додав опис на YouTube.')).not.toBeInTheDocument();expect(screen.queryByRole('heading',{name:'Опис заняття'})).not.toBeInTheDocument();
  });
  it('restores direct point routes and browser Back between theory screens',async()=>{
    history.replaceState({},'',ruleLink(1,'synthetic-n1'));render(<TheoryPage/>);await screen.findByText(block.body);
    fireEvent.click(screen.getByRole('button',{name:'Назад'}));await screen.findByRole('textbox',{name:'Пошук у ПДР'});
    await act(async()=>{history.replaceState({},'','#theory/videos');window.dispatchEvent(new PopStateEvent('popstate'));});
    await screen.findByRole('heading',{name:'Відеолекції ПДР'});
  });
  it('rejects unsafe video identifiers and invalid timecodes',()=>{
    expect(()=>youtubeEmbed('../secret',1)).toThrow();expect(()=>youtubeEmbed(lecture.youtube_id,-1)).toThrow();
    expect(duration(7724)).toBe('2:08:44');expect(duration(null)).toBe('Тривалість не отримано');
  });
  it('offers the YouTube link when embedding is explicitly blocked',async()=>{
    const original=vi.mocked(fetch).getMockImplementation()!;
    vi.mocked(fetch).mockImplementation((u,i)=>String(u).startsWith('/api/theory/videos/')?ok({...lecture,embedding_status:'blocked'}):original(u,i));
    history.replaceState({},'','#theory/video/31');render(<TheoryPage/>);
    expect(await screen.findByRole('alert')).toHaveTextContent('Вбудований перегляд недоступний');
    expect(screen.queryByTitle(lecture.title)).not.toBeInTheDocument();
    expect(screen.getByRole('link',{name:/Відкрити на YouTube/})).toBeInTheDocument();
  });
  it('reads multiple full theory topics without remounting video or writing reading progress',async()=>{
    const second={...block,id:22,locator:'synthetic-n2',body:'Synthetic second topic text.'};
    const topics=[{id:'one',title:'Synthetic topic one',section_number:1,block_ids:[21],start_seconds:15},
      {id:'two',title:'Synthetic topic two',section_number:1,block_ids:[22],start_seconds:30}];
    const original=vi.mocked(fetch).getMockImplementation()!;
    vi.mocked(fetch).mockImplementation((url,init)=>{
      if(String(url).startsWith('/api/theory/videos/')){const params=new URL(String(url),'http://localhost').searchParams;return ok({...lecture,theory_topics:topics,start_seconds:Number(params.get('start')),end_seconds:params.has('end')?Number(params.get('end')):null});}
      if(String(url).startsWith('/api/theory/sections/'))return ok({revision,section:{...section,blocks:[block,second]}});
      return original(url,init);
    });
    history.replaceState({},'','#theory/video/31');render(<TheoryPage/>);
    const iframe=await screen.findByTitle(lecture.title) as HTMLIFrameElement;
    const src=iframe.src,post=vi.spyOn(iframe.contentWindow!,'postMessage');
    const message=(event:string,info:unknown)=>window.dispatchEvent(new MessageEvent('message',{source:iframe.contentWindow,origin:'https://www.youtube-nocookie.com',data:JSON.stringify({event,info})}));
    act(()=>message('onStateChange',3)); // Buffering still represents active playback.
    expect(document.querySelectorAll('.lecture-topic[open]')).toHaveLength(0);
    fireEvent.click(screen.getByText('Synthetic topic one'));await screen.findByText(block.body);
    fireEvent.click(screen.getByText('Synthetic topic two'));await screen.findByText(second.body);
    expect(document.querySelectorAll('.lecture-topic[open]')).toHaveLength(2);
    expect(screen.getByTitle(lecture.title)).toBe(iframe);
    fireEvent.click(screen.getByRole('button',{name:'Дивитися з 0:15'}));
    await waitFor(()=>expect(post.mock.calls.some(([data])=>JSON.parse(String(data)).func==='seekTo')).toBe(true));
    expect(post.mock.calls.some(([data])=>JSON.parse(String(data)).func==='pauseVideo')).toBe(false);
    expect(iframe.src).toBe(src);expect(screen.getByTitle(lecture.title)).toBe(iframe);
    expect(document.querySelectorAll('.lecture-topic[open]')).toHaveLength(2);
    const count=()=>post.mock.calls.filter(([d])=>JSON.parse(String(d)).func==='seekTo').length;
    const previous=count();fireEvent.click(screen.getByRole('button',{name:'Дивитися з 0:15'}));
    await waitFor(()=>expect(count()).toBeGreaterThan(previous));
    expect(vi.mocked(fetch).mock.calls.filter(([url])=>url==='/api/theory/progress')).toHaveLength(0);
    expect(vi.mocked(fetch).mock.calls.filter(([url])=>String(url).startsWith('/api/theory/sections/'))).toHaveLength(1);
    fireEvent.click(screen.getByText('Synthetic topic one'));expect(document.querySelectorAll('.lecture-topic[open]')).toHaveLength(1);
  });
  it('does not seek to a timestamp rejected by the backend',async()=>{
    const original=vi.mocked(fetch).getMockImplementation()!;let deny=false;
    vi.mocked(fetch).mockImplementation((url,init)=>{
      if(String(url).startsWith('/api/theory/videos/'))return deny?Promise.resolve({ok:false,status:403,json:async()=>({detail:'Synthetic exam guard'})} as Response):ok({...lecture,start_seconds:0,chapters:[{id:1,start_seconds:15,end_seconds:40,title:'Synthetic chapter'}]});
      return original(url,init);
    });
    history.replaceState({},'','#theory/video/31');render(<TheoryPage/>);
    const iframe=await screen.findByTitle(lecture.title) as HTMLIFrameElement;const post=vi.spyOn(iframe.contentWindow!,'postMessage');
    deny=true;fireEvent.change(screen.getByRole('combobox',{name:'Момент лекції'}),{target:{value:'15'}});
    await screen.findByRole('alert');expect(screen.getByTitle(lecture.title)).toBe(iframe);
    expect(post.mock.calls.some(([d])=>JSON.parse(String(d)).func==='seekTo')).toBe(false);
  });
  it('shows complete individual topics when the running API omits theory_topics and block_id',async()=>{
    const second={...block,id:22,locator:'synthetic-n2',body:'Synthetic second full paragraph.'};
    const original=vi.mocked(fetch).getMockImplementation()!;
    vi.mocked(fetch).mockImplementation((url,init)=>{
      if(String(url).startsWith('/api/theory/videos/'))return ok({...lecture,segments:[{id:8,start_seconds:35,end_seconds:40,title:'Synthetic point fragment',references:[{locator:block.locator,section_number:1}]}]});
      if(String(url).startsWith('/api/theory/sections/'))return ok({revision,section:{...section,blocks:[{...block,video_explanations:[{id:8,video_id:lecture.id,start_seconds:35,end_seconds:40}]},second]}});
      return original(url,init);
    });
    history.replaceState({},'','#theory/video/31');render(<TheoryPage/>);
    const title=await screen.findByText('1. Synthetic section');
    expect(title.closest('details')).not.toHaveAttribute('open');fireEvent.click(title);
    await screen.findByText(block.body);expect(screen.getByText(second.body)).toBeVisible();
    expect(screen.getByRole('button',{name:'Дивитися з 0:35'})).toBeVisible();
    expect(screen.queryByText('Розділи лекції')).not.toBeInTheDocument();
    expect(screen.queryByText('Перевірені фрагменти')).not.toBeInTheDocument();
    expect(screen.queryByText('Інші відеофрагменти')).not.toBeInTheDocument();
    expect(vi.mocked(fetch).mock.calls.filter(([url])=>url==='/api/theory/progress')).toHaveLength(0);
  });
});
