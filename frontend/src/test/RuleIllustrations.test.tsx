import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { RuleIllustrations } from '../components/RuleIllustrations';
import type { RuleIllustration } from '../theory';
// Transport-only fixtures. Never published as PDR artwork or seeded into the DB.
const pending:RuleIllustration={id:123,point_code:'1.10',title:'Synthetic source fixture',source_url:'https://example.org/source.jpg',copyright_holder:'Synthetic author',usage_permission:'No permission',permission_url:null,status:'needs_permission',url:null};
const approved:RuleIllustration={...pending,id:124,status:'approved',usage_permission:'Synthetic test permission only',url:'/api/theory/illustrations/124',width:600,height:900};
describe('Permission-aware rule illustrations',()=>{
  beforeEach(()=>vi.stubGlobal('ResizeObserver',class { observe(){} disconnect(){} }));
  it('shows only a source link for restricted artwork and never requests a remote image',()=>{
    render(<RuleIllustrations items={[pending]}/>);
    expect(screen.queryByRole('img')).not.toBeInTheDocument();
    const link=screen.getByRole('link',{hidden:true,name:/Переглянути ілюстрацію в джерелі/});
    expect(link).toHaveAttribute('href',pending.source_url);expect(link).toHaveAttribute('rel','noopener noreferrer');
    expect(screen.getByText(/потрібен дозвіл/)).toBeInTheDocument();
  });
  it('renders a permission-cleared local original with natural dimensions and fullscreen zoom',()=>{
    render(<RuleIllustrations items={[approved]}/>);
    const image=screen.getByRole('img');expect(image).toHaveAttribute('src',approved.url);expect(image).toHaveAttribute('loading','lazy');
    expect(image).toHaveAttribute('width','600');expect(image).toHaveAttribute('height','900');
    fireEvent.click(screen.getByRole('button',{name:/Збільшити: Synthetic/}));
    expect(screen.getByRole('dialog')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button',{name:'Збільшити ілюстрацію'}));expect(screen.getByRole('button',{name:'Скинути масштаб'})).toHaveTextContent('150%');
    fireEvent.click(screen.getByRole('button',{name:'Скинути масштаб'}));expect(screen.getByRole('button',{name:'Зменшити ілюстрацію'})).toBeDisabled();
    fireEvent.click(screen.getByRole('button',{name:'Закрити ілюстрацію'}));expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });
  it('falls back to a source link after an unavailable local image, with no placeholder',()=>{
    render(<RuleIllustrations items={[approved]}/>);fireEvent.error(screen.getByRole('img'));
    expect(screen.queryByRole('img')).not.toBeInTheDocument();expect(screen.getByRole('link',{hidden:true,name:/Переглянути/})).toHaveAttribute('href',approved.source_url);
  });
  it('keeps the alternative description and attribution in the compact illustration viewer',()=>{
    render(<RuleIllustrations items={[{...approved,permission_url:'https://example.org/terms'}]} compact/>);
    expect(screen.getByRole('img',{name:approved.title})).toBeVisible();
    expect(document.querySelector('figcaption')).toBeNull();
    expect(screen.queryByText(approved.copyright_holder)).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button',{name:/Збільшити: Synthetic/}));
    expect(screen.getByRole('dialog')).toBeVisible();
    expect(screen.getByText(approved.copyright_holder)).toBeVisible();
    expect(screen.getByRole('link',{name:'Оригінал'})).toHaveAttribute('href',approved.source_url);
    expect(screen.getByRole('link',{name:'Умови використання'})).toHaveAttribute('href','https://example.org/terms');
  });
  it('refuses remote image URLs, dangerous source schemes and credentials',()=>{
    render(<RuleIllustrations items={[{...approved,url:'https://example.org/remote.png'}, {...pending,id:200,source_url:'javascript:alert(1)'},{...pending,id:201,source_url:'https://user:secret@example.org/a'}]}/>);
    expect(screen.queryByRole('img')).not.toBeInTheDocument();expect(screen.getAllByRole('link',{hidden:true})).toHaveLength(1);
  });
  it('renders nothing when no existing illustration is known',()=>{
    const {container}=render(<RuleIllustrations/>);expect(container).toBeEmptyDOMElement();
  });
  it('accepts only original question image URLs in question-review context',()=>{
    render(<RuleIllustrations context={{kind:'question'}} items={[
      {...approved,url:'/api/images/124'},
      {...approved,id:125,url:'/api/theory/illustrations/125'},
      {...approved,id:126,url:'https://example.org/a.png'},
    ]}/>);
    expect(screen.getAllByRole('img')).toHaveLength(1);expect(screen.getByRole('img')).toHaveAttribute('src','/api/images/124');
  });
  it('uses natural proportions even when an original loads after opening the viewer',()=>{
    render(<RuleIllustrations context={{kind:'question'}} items={[{...approved,width:undefined,height:undefined,url:'/api/images/124'}]}/>);
    fireEvent.click(screen.getByRole('button',{name:/Збільшити: Synthetic/}));
    const image=screen.getAllByRole('img').at(-1)!;
    Object.defineProperty(image,'naturalWidth',{value:900});Object.defineProperty(image,'naturalHeight',{value:300});fireEvent.load(image);
    expect(image).toHaveAttribute('width','900');expect(image).toHaveAttribute('height','300');
  });
  it('accepts only the media path for the current explanation run, question and selection',()=>{
    render(<RuleIllustrations context={{runId:'run-a',questionId:12}} items={[
      {...approved,url:'/api/runs/run-a/questions/12/explanation/illustrations/124'},
      {...approved,id:125,url:'/api/runs/run-b/questions/12/explanation/illustrations/125'},
      {...approved,id:126,url:'/api/runs/run-a/questions/13/explanation/illustrations/126'},
      {...approved,id:127,url:'/api/theory/illustrations/127'},
      {...approved,id:128,url:'/api/runs/run-a/questions/12/explanation/illustrations/999'},
    ]}/>);
    expect(screen.getAllByRole('img')).toHaveLength(1);expect(screen.getByRole('img')).toHaveAttribute('src','/api/runs/run-a/questions/12/explanation/illustrations/124');
  });
});
