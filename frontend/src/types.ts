export type QuestionFilter = 'all' | 'mistakes' | 'new' | 'correct' | 'saved';
export interface Topic { id: number; code: string; title: string; question_count: number; answered_unique?: number; progress_percent?: number; correct_answers?: number; incorrect_answers?: number; filter_counts?: Record<QuestionFilter, number> }
export const CATEGORY_CODES = ['A', 'A1', 'B', 'B1', 'BE', 'C', 'C1', 'CE', 'C1E', 'D', 'D1', 'DE', 'D1E', 'T'] as const;
export type CategoryCode = typeof CATEGORY_CODES[number];
export interface CategorySummary { code: CategoryCode; topic_count: number; question_count: number }
export interface Option { ordinal: number; body: string }
export interface QuestionImage { id: number; ordinal: number; url: string }
// Public GET model deliberately has no correct-answer field.
export interface Question { id: number; topic_id: number; source_key: string; body: string; options: Option[]; images: QuestionImage[]; bookmarked?: boolean; mistake_count?: number; attempt_count?: number }
export interface QuestionPage { items: Question[]; total: number; page: number; page_size: number; total_pages: number }
export interface AnswerResult { question_id: number; selected_ordinal: number; is_correct: boolean; correct_ordinal: number; correct_answer: Option; history_saved: boolean; run_id?: string; attempt_id?: string; answered_at?: string }
export type TestSize = number | '10' | '20' | 'all';
export interface Session { topic: Topic; questions: Question[]; size: TestSize; startedAt: number; index: number; answers: Record<number, AnswerResult>; finished: boolean; categories: CategoryCode[]; runId: string; filter: QuestionFilter }
export interface ServerRun { id: string; mode: string; category_codes: CategoryCode[]; selection_filter: QuestionFilter; started_at: string; finished_at: string | null; questions: Question[]; answers: AnswerResult[] }
