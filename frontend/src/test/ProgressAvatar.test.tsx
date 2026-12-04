import { render, screen } from '@testing-library/react';
import { expect, it } from 'vitest';
import { ProgressAvatar } from '../components/ProgressAvatar';
import { questionProgress } from '../hooks/useProgressStatistics';
import type { ProgressStatistics } from '../preferences';

it('uses the server percentage of unique questions ever answered correctly in the selected scope', () => {
  const overall={answered_unique:7,correct_unique:5,correct_answers:90,incorrect_answers:10,bookmarked:0,completed_exams:0};
  const stats:ProgressStatistics={overall,selected_categories:['B'],selected:{...overall,total_questions:7,progress_percent:71}};
  expect(questionProgress(stats)).toBe(71);
  expect(questionProgress({...stats,overall:{...overall,correct_answers:1000}})).toBe(71);
  expect(questionProgress({...stats,selected:{...stats.selected!,progress_percent:86}})).toBe(86);
  expect(questionProgress({...stats,selected:{...stats.selected!,total_questions:0}})).toBe(0);
  expect(questionProgress(null)).toBe(0);
});

it('renders the same account initial and ring value at both sizes, with no guest ring', () => {
  const {container,rerender}=render(<>
    <ProgressAvatar authenticated login="student@example.test" progress={25}/>
    <ProgressAvatar authenticated large login="student@example.test" progress={25}/>
  </>);
  expect(screen.getAllByText('S')).toHaveLength(2);
  expect([...container.querySelectorAll('.progress-avatar-value')].map(el=>el.getAttribute('stroke-dasharray'))).toEqual(['25 100','25 100']);
  rerender(<ProgressAvatar authenticated={false}/>);
  expect(container.querySelector('.progress-avatar-ring')).toBeNull();
  rerender(<ProgressAvatar authenticated login="+380501234567" progress={25}/>);
  expect(container.querySelector('.progress-avatar-center svg')).not.toBeNull();
  expect(container.querySelector('.progress-avatar-center')).not.toHaveTextContent('+');
});
