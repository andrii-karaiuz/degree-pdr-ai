import { render, screen } from '@testing-library/react';
import { expect, it } from 'vitest';
import { ReviewProgress } from '../components/ReviewProgress';
import { ActiveAnswerTime } from '../hooks/useReviewAnswerTime';

it('keeps the same lesson total while the remaining stages change',()=>{
  const progress={total:20,before:4,stage:2,stages:5};
  const {rerender}=render(<ReviewProgress progress={progress} answered={5}/>);
  expect(screen.getAllByRole('progressbar')).toHaveLength(1);
  expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow','5');
  expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuemax','20');
  rerender(<ReviewProgress progress={{...progress,stage:3,stages:6}} answered={7}/>);
  expect(screen.queryByText(/Етап 3/)).not.toBeInTheDocument();
  expect(screen.getByText('Виконано 7 із 20')).toBeInTheDocument();
});

it('omits progress for short reviews',()=>{
  render(<ReviewProgress progress={{total:6,before:2,stage:2,stages:2}} answered={2}/>);
  expect(screen.queryByRole('progressbar')).not.toBeInTheDocument();
});

it('does not charge loading, a background tab or a reference dialog to thinking time',()=>{
  const clock=new ActiveAnswerTime(0);
  clock.update(10_000,true,true);
  clock.update(14_000,false);
  clock.update(74_000,true,true);
  clock.update(78_000,false);
  clock.update(90_000,true,true);
  expect(clock.bucket(92_000)).toBe('5_to_15s');
});

it('does not add late activity retroactively after the idle cutoff',()=>{
  const clock=new ActiveAnswerTime(0);
  // Only 3 seconds of an available question fall before the idle deadline.
  clock.update(57_000,true);
  clock.update(100_000,true,true);
  expect(clock.bucket(101_000)).toBe('under_5s');
  expect(new ActiveAnswerTime(0).bucket(1000)).toBeUndefined();
});
