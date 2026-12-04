// Clearly synthetic UI fixtures; no generated exam data is sent to PostgreSQL.
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { ExamPage } from '../components/ExamPage';
import type { ExamAttempt, ExamOptions } from '../types';
import { fetchCurrentExam, fetchExam, fetchExamHistory, fetchExamOptions, finishExam, startExam, submitAnswer, personal } from '../api';

vi.mock('../api', () => ({ fetchCurrentExam: vi.fn(), fetchExam: vi.fn(), fetchExamHistory: vi.fn(), fetchExamOptions: vi.fn(), finishExam: vi.fn(), startExam: vi.fn(), submitAnswer: vi.fn(), personal:vi.fn(), setBookmark: vi.fn(), safeImageUrl: (url: string) => url }));
let record: ExamAttempt, created: boolean;
const options: ExamOptions = { categories: [{ code: 'B', groups: {}, unassigned: 2, available: true }], quotas: { road_rules: 10, safety: 4, vehicle: 4, first_aid: 2 }, duration_seconds: 1200, maximum_errors: 2, mapping_version: 'synthetic-test', official_classifier_verified: false, notice: 'Synthetic mapping notice' };
const props = () => ({ initialCategories: ['B'] as const as ['B'], exitRequested: false, onGuardChange: vi.fn(), onContinue: vi.fn(), onExited: vi.fn() });
beforeEach(() => {
  localStorage.clear(); created = false; vi.clearAllMocks();
  record = { id: 'synthetic-exam', mode: 'exam', run_type: 'standard', category_codes: ['B'], selection_filter: 'all', started_at: '2026-11-13T00:00:00Z', finished_at: null,
    questions: Array.from({ length: 20 }, (_, i) => ({ id: i + 1, topic_id: 7, source_key: `99:${i + 1}`, body: `SYNTHETIC EXAM ${i + 1}`, options: [{ ordinal: 1, body: `TOKEN A ${i + 1}` }, { ordinal: 2, body: `TOKEN B ${i + 1}` }], images: [] })), answers: [],
    exam: { run_id: 'synthetic-exam', category_code: 'B', deadline_at: '2026-11-13T00:20:00Z', server_now: '2026-11-13T00:00:00Z', remaining_seconds: 1200, status: 'active', finish_reason: null, ended_at: null, correct_count: 0, incorrect_count: 0, unanswered_count: 20, elapsed_seconds: 0, mapping_version: 'synthetic-test', official_classifier_verified: false } };
  vi.mocked(fetchExamOptions).mockResolvedValue(options); vi.mocked(fetchExamHistory).mockResolvedValue([]);
  vi.mocked(fetchCurrentExam).mockImplementation(async () => created ? structuredClone(record) : null);
  vi.mocked(fetchExam).mockImplementation(async () => structuredClone(record));
  vi.mocked(startExam).mockImplementation(async () => { created = true; return structuredClone(record); });
  vi.mocked(finishExam).mockImplementation(async () => { record.exam.status = 'failed'; record.exam.finish_reason = 'voluntary'; return structuredClone(record); });
  vi.mocked(submitAnswer).mockImplementation(async (question, ordinal) => {
    const answer = { question_id: question.id, selected_ordinal: ordinal, is_correct: ordinal === 1, correct_ordinal: 1, correct_answer: question.options[0], history_saved: true };
    record.answers.push(answer); record.exam.correct_count += Number(answer.is_correct); record.exam.incorrect_count += Number(!answer.is_correct); record.exam.unanswered_count--;
    if (record.exam.incorrect_count === 3) { record.exam.status = 'failed'; record.exam.finish_reason = 'third_error'; }
    return answer;
  });
});

it('uses one category, the supplied rules and the server start request', async () => {
  render(<ExamPage {...props()} />); await screen.findByRole('heading', { name: 'Тренувальний іспит' });
  expect(screen.getByRole('combobox')).not.toHaveAttribute('multiple'); expect(screen.getByRole('combobox')).toHaveValue('B'); expect(screen.queryByText('Synthetic mapping notice')).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: 'ПОЧАТИ ІСПИТ' })); await screen.findByRole('heading', { name: 'SYNTHETIC EXAM 1' });
  expect(startExam).toHaveBeenCalledTimes(1); expect(startExam).toHaveBeenCalledWith('B', expect.any(String));
  expect(document.querySelectorAll('.carousel-number')).toHaveLength(20); expect(screen.getByRole('timer')).toHaveTextContent('20:00');
  expect(document.querySelector('.answer-option.correct')).not.toBeInTheDocument();
  expect(screen.queryByRole('button',{name:'Пояснення'})).not.toBeInTheDocument();expect(personal).not.toHaveBeenCalled();
});
it('uses the same grouped citations and preserves the school note in completed-exam review',async()=>{
 created=true;record.exam.status='failed';record.exam.finish_reason='voluntary';
 record.answers=[{question_id:1,selected_ordinal:2,is_correct:false,correct_ordinal:1,correct_answer:record.questions[0].options[0],history_saved:true}];
 Object.assign(record.exam,{incorrect_count:1,unanswered_count:19});
 const rule={block_id:100,point_code:'4.16',section_number:4,locator:'parent',body:'4.16. Synthetic parent:',application_text:'',edition_date:'2026-10-14'};
 vi.mocked(personal).mockResolvedValue({status:'ready',rules:[rule,{...rule,block_id:101,locator:'child',body:'а) Synthetic exam subpoint.'}],author_note:{text:'Synthetic retained note.',source_title:'Synthetic source',source_url:'https://example.org/norm'}});
 render(<ExamPage {...props()}/>);await screen.findByRole('heading',{name:'Іспит не складено'});
 fireEvent.click(screen.getByText('99:1 · SYNTHETIC EXAM 1'));
 fireEvent.click(screen.getByRole('button',{name:'Пояснення'}));
 expect(await screen.findAllByRole('heading',{name:'Відповідно до пункту 4.16 ПДР України'})).toHaveLength(1);
 expect(screen.getAllByText('Редакція від 2026-10-14')).toHaveLength(1);
 expect(screen.getAllByRole('link',{name:'Перейти до теорії'})).toHaveLength(1);
 expect(screen.getByText('а) Synthetic exam subpoint.')).toBeVisible();
 expect(screen.getByRole('complementary',{name:'Примітка автошколи'})).toHaveTextContent('Synthetic retained note.');
 expect(personal).toHaveBeenCalledWith('/api/runs/synthetic-exam/questions/1/explanation',expect.anything());
});
it('recovers a committed start after a lost HTTP response instead of creating another attempt', async () => {
  vi.mocked(startExam).mockImplementation(async () => { created = true; throw Error('Synthetic lost reply'); });
  render(<ExamPage {...props()} />); await screen.findByRole('button', { name: 'ПОЧАТИ ІСПИТ' }); fireEvent.click(screen.getByRole('button', { name: 'ПОЧАТИ ІСПИТ' }));
  await screen.findByRole('heading', { name: 'SYNTHETIC EXAM 1' }); expect(startExam).toHaveBeenCalledTimes(1);
});
it('restores the active exam even if optional configuration or history requests fail', async () => {
  created = true; vi.mocked(fetchExamOptions).mockRejectedValue(new Error('Synthetic configuration outage')); vi.mocked(fetchExamHistory).mockRejectedValue(new Error('Synthetic history outage'));
  render(<ExamPage {...props()} />); await screen.findByRole('heading', { name: 'SYNTHETIC EXAM 1' });
  expect(startExam).not.toHaveBeenCalled(); expect(screen.getByRole('timer')).toHaveTextContent('20:00');
});
it('restores the server attempt, saved answer and carousel position without calling start', async () => {
  created = true; const answer = { question_id: 1, selected_ordinal: 2, is_correct: false, correct_ordinal: 1, correct_answer: record.questions[0].options[0], history_saved: true };
  record.answers = [answer]; record.exam.incorrect_count = 1; record.exam.unanswered_count = 19; localStorage.setItem('pdr:exam:index:synthetic-exam', '4');
  render(<ExamPage {...props()} />); await screen.findByRole('heading', { name: 'SYNTHETIC EXAM 5' });
  expect(startExam).not.toHaveBeenCalled(); expect(document.querySelector('.quiz-counter')).toHaveTextContent('5 / 20');
  fireEvent.click(screen.getByRole('button', { name: 'Перейти до запитання 1' })); expect(screen.getByRole('button', { name: /TOKEN B 1/ })).toBeDisabled();
});
it('uses the server third-error decision and does not send a separate finish on auto-completion', async () => {
  created = true;
  for (const id of [1, 2]) record.answers.push({ question_id: id, selected_ordinal: 2, is_correct: false, correct_ordinal: 1, correct_answer: record.questions[id - 1].options[0], history_saved: true });
  record.exam.incorrect_count = 2; record.exam.unanswered_count = 18;
  render(<ExamPage {...props()} />); await screen.findByRole('heading', { name: 'SYNTHETIC EXAM 1' });
  fireEvent.click(screen.getByRole('button', { name: 'Перейти до запитання 3' })); fireEvent.click(screen.getByRole('button', { name: /TOKEN B 3/ }));
  await screen.findByRole('heading', { name: 'Іспит не складено' }); expect(document.querySelectorAll('.result-stats strong')[1]).toHaveTextContent('3'); expect(document.querySelectorAll('.result-stats strong')[2]).toHaveTextContent('17');
  expect(finishExam).not.toHaveBeenCalled(); expect(submitAnswer).toHaveBeenCalledWith(expect.objectContaining({ id: 3 }), 2, undefined, ['B'], record.id, expect.any(String), 'exam');
});
it('restores a timed-out result with neutral unanswered questions', async () => {
  created = true; record.exam.status = 'failed'; record.exam.finish_reason = 'timeout'; record.exam.elapsed_seconds = 1200; record.exam.remaining_seconds = 0;
  render(<ExamPage {...props()} />); await screen.findByRole('heading', { name: 'Іспит не складено' });
  expect(screen.getByText('20:00')).toBeInTheDocument(); expect(document.querySelectorAll('.result-stats strong')[1]).toHaveTextContent('0'); expect(document.querySelectorAll('.result-stats strong')[2]).toHaveTextContent('20');
  expect(startExam).not.toHaveBeenCalled(); expect(submitAnswer).not.toHaveBeenCalled();
});
it('guards header exit, continues in place and can finish voluntarily with the existing dialog', async () => {
  created = true; const callbacks = props(); render(<ExamPage {...callbacks} exitRequested />);
  await screen.findByRole('heading', { name: 'Вийти з тесту?' }); fireEvent.click(screen.getByRole('button', { name: 'Продовжити тест' })); expect(callbacks.onContinue).toHaveBeenCalled(); expect(finishExam).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button', { name: 'Назад' })); fireEvent.click(screen.getByRole('button', { name: 'Результати' }));
  await screen.findByRole('heading', { name: 'Іспит не складено' }); expect(finishExam).toHaveBeenCalledTimes(1); await waitFor(() => expect(callbacks.onGuardChange).toHaveBeenLastCalledWith(false));
});
it.each([
  { status: 'failed' as const, reason: 'voluntary' as const, correct: 2, incorrect: 0, unanswered: 18, percent: '10%', heading: 'Іспит не складено' },
  { status: 'passed' as const, reason: 'completed' as const, correct: 18, incorrect: 2, unanswered: 0, percent: '90%', heading: 'Іспит складено' },
])('shows the concise $status result and percentage of the entire exam without changing the saved reason', async ({ status, reason, correct, incorrect, unanswered, percent, heading }) => {
  created = true; Object.assign(record.exam, { status, finish_reason: reason, correct_count: correct, incorrect_count: incorrect, unanswered_count: unanswered });
  const before = structuredClone(record);
  render(<ExamPage {...props()} />); await screen.findByRole('heading', { name: heading });
  expect(screen.getByLabelText('Результат у відсотках')).toHaveTextContent(percent);
  expect(document.querySelectorAll('.result-stats strong')[0]).toHaveTextContent(String(correct));
  expect(document.querySelectorAll('.result-stats strong')[1]).toHaveTextContent(String(incorrect));
  expect(document.querySelectorAll('.result-stats strong')[2]).toHaveTextContent(String(unanswered));
  expect(screen.queryByText('РЕЗУЛЬТАТ ТРЕНУВАЛЬНОГО ІСПИТУ')).not.toBeInTheDocument();
  expect(screen.queryByText(/Категорія B ·/)).not.toBeInTheDocument();
  expect(document.querySelector('.exam-result-screen > .lead')).not.toBeInTheDocument();
  expect(record).toEqual(before); expect(finishExam).not.toHaveBeenCalled(); expect(submitAnswer).not.toHaveBeenCalled();
  expect(screen.getByRole('button', { name: 'Новий іспит' })).toBeEnabled();
});
