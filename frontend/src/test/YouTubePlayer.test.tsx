import { act, render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { YouTubePlayer } from '../components/YouTubePlayer';
import { reportVideoStart } from '../studyActivity';
import type { Lecture } from '../theory';

vi.mock('../studyActivity', () => ({ reportVideoStart: vi.fn().mockResolvedValue({}) }));

const video: Lecture = {
  id: 31, youtube_id: 'Synthetic31', title: 'Тестова лекція', description: '',
  duration_seconds: 120, thumbnail_url: '', embedding_status: 'unknown',
  mapping_status: 'declared_title', mappings: [], watch_url: 'https://www.youtube.com/watch?v=Synthetic31',
};

it('reports a real player start once without waiting for time to advance', async () => {
  render(<YouTubePlayer video={video} start={0} trackStudy />);
  const frame = screen.getByTitle(video.title) as HTMLIFrameElement;
  const origin = 'https://www.youtube-nocookie.com';
  function message(state: number, source = frame.contentWindow, sender = origin) {
    window.dispatchEvent(new MessageEvent('message', {
      source, origin: sender, data: JSON.stringify({event: 'onStateChange', info: state}),
    }));
  }
  await act(async () => {
    message(5);
    message(3);
    message(1, window);
    message(1, frame.contentWindow, 'https://example.test');
  });
  expect(reportVideoStart).not.toHaveBeenCalled();
  await act(async () => message(1));
  expect(reportVideoStart).toHaveBeenCalledWith(video.id);
  await act(async () => {
    message(1);
    message(3);
    message(1);
  });
  expect(reportVideoStart).toHaveBeenCalledTimes(1);
});
