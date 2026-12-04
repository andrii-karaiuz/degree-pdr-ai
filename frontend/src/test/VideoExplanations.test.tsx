import {render,screen} from '@testing-library/react';
import {describe,it,expect} from 'vitest';
import {VideoExplanationLinks} from '../components/VideoExplanationLinks';
import {videoLink,youtubeEmbed} from '../theory';

const video={kind:'lecture' as const,id:31,video_id:14,youtube_id:'C2BBKodAOFw',lecture_title:'Synthetic lecture',title:'Synthetic verified fragment',summary:'Synthetic transport fixture',start_seconds:1112,end_seconds:1132};
describe('Reviewed video links',()=>{
 it('opens the exact fragment in a separate tab so the quiz remains mounted',()=>{
  render(<VideoExplanationLinks items={[video]}/>);
  const link=screen.getByRole('link',{name:'Відеопояснення · 18:32'});
  expect(link).toHaveAttribute('href','#theory/video/14/1112/1132');
  expect(link).toHaveAttribute('target','_blank');
  expect(screen.getByText(/Synthetic lecture/)).toBeInTheDocument();
 });
 it('renders nothing when backend has no verified selection',()=>{
  const {container}=render(<VideoExplanationLinks items={[]}/>);expect(container).toBeEmptyDOMElement();
 });
 it('keeps theory links compact',()=>{
  render(<VideoExplanationLinks items={[video]} compact/>);
  expect(screen.queryByText('Synthetic transport fixture')).not.toBeInTheDocument();
 });
 it('sets both iframe limits without autoplay',()=>{
  const url=new URL(youtubeEmbed(video.youtube_id,1112,1132));
  expect(url.searchParams.get('start')).toBe('1112');expect(url.searchParams.get('end')).toBe('1132');
  expect(url.searchParams.get('autoplay')).toBeNull();expect(url.searchParams.get('enablejsapi')).toBe('1');
  expect(videoLink(14,1112,1132)).toBe('#theory/video/14/1112/1132');
 });
 it('rejects invalid ranges',()=>{expect(()=>youtubeEmbed(video.youtube_id,1112,1100)).toThrow();});
});
