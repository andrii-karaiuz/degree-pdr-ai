export type QuestionFilter = 'all' | 'mistakes' | 'new' | 'correct' | 'saved';
export type RunType = 'standard' | 'random' | 'search';
export type SearchMaterial='all'|'rules'|'school_note'|'video';
export interface SearchSpec {query:string;match:'words'|'phrase';sort:'relevance'|'number';focusId?:number;material?:SearchMaterial}
export interface SearchItem {id:number;source_key:string;excerpt:string;topic_id:number;topic_code:string;topic_title:string;attempt_count:number;mistake_count:number;latest_correct:boolean|null;bookmarked:boolean;matched_in_options:boolean;image?:{id:number;url:string}|null}
export interface SearchPage {items:SearchItem[];total:number;page:number;page_size:number;total_pages:number;ranking_method:string;exact_identifier?:string|null;excluded_by?:'category'|'history'|'material'|null;category_required?:boolean}
export interface Topic { id: number; code: string; title: string; question_count: number; answered_unique?: number; correct_unique?: number; current_mistakes?: number; progress_percent?: number; correct_answers?: number; incorrect_answers?: number; filter_counts?: Record<QuestionFilter, number> }
export const CATEGORY_CODES = ['A', 'A1', 'B', 'B1', 'BE', 'C', 'C1', 'CE', 'C1E', 'D', 'D1', 'DE', 'D1E', 'T'] as const;
export type CategoryCode = typeof CATEGORY_CODES[number];
export interface CategorySummary { code: CategoryCode; topic_count: number; question_count: number }
export interface Option { ordinal: number; body: string }
export interface QuestionImage { id: number; ordinal: number; url: string }
// Public GET model deliberately has no correct-answer field.
export interface Question { id: number; topic_id: number; source_key: string; body: string; options: Option[]; images: QuestionImage[]; bookmarked?: boolean; mistake_count?: number; attempt_count?: number;loaded?:boolean }
export interface QuestionPage { items: Question[]; total: number; page: number; page_size: number; total_pages: number }
export interface RankedQuestion extends Question { ranking: { position: number|null; selection_source?:'video_seed'|'editorial_addition'|'statistics'; learner_profiles: number; first_errors: number; error_percent: number|null; initial_rank?:number|null; initial_score?:number|null; current_score?:number; smoothed_error_percent?:number; evidence_weight?:number; calculated_at?:string } }
export interface DifficultyList { items: RankedQuestion[]; total: number; max_questions: number|null; minimum_profiles: number; seed_count?:number; source: 'local_learner_history'|'reviewed_video_prior_and_local_history'; method: 'first_answer_error_rate'|'smoothed_first_answer_blend_v1'; status: 'ready' | 'insufficient_data'; calculated_at: string }
export interface AnswerResult { question_id: number; selected_ordinal: number; is_correct: boolean; correct_ordinal?: number; correct_answer?: Option; history_saved: boolean; run_id?: string; attempt_id?: string; answered_at?: string }
export type TestSize = number | '10' | '20' | 'all';
export type PracticeSource = 'topic'|'random'|'search'|'difficult'|'author'|'saved'|'mistakes'|'adaptive';
export type ReviewProgressData={total:number;before:number;stage:number;stages:number};
type ReviewPoint={section:number;locator:string;title?:string};
export interface PracticeLaunch {source:PracticeSource;scrollY:number;reviewPoint?:ReviewPoint;reviewRules?:Record<number,ReviewPoint>;reviewDemo?:number;reviewPlanId?:string;reviewLessonId?:string;reviewProgress?:ReviewProgressData;reviewTimingAllowed?:boolean}
export type ReviewOutcome = {outcome:'passed'|'mistakes';due_on:string|null};
export interface Session { launch?:PracticeLaunch; topic: Topic; questions: Question[]; size: TestSize; startedAt: number; index: number; answers: Record<number, AnswerResult>; finished: boolean; categories: CategoryCode[]; runId: string; filter: QuestionFilter; runType: RunType; review?:ReviewOutcome }
export interface ServerRun { id: string; mode: string; run_type: RunType; category_codes: CategoryCode[]; selection_filter: QuestionFilter; started_at: string; finished_at: string | null; questions: Question[]; answers: AnswerResult[];question_ids?:number[];question_count?:number;session_type?:RunType;review_position?:number;review_progress?:ReviewProgressData;review_timing_allowed?:boolean;study_source?:Exclude<PracticeSource,'adaptive'>|null;study_topic?:Pick<Topic,'title'|'id'|'code'>|null }
export interface ExamState { run_id: string; category_code: CategoryCode; deadline_at: string; server_now: string; remaining_seconds: number; status: 'active' | 'passed' | 'failed'; finish_reason: 'completed' | 'third_error' | 'timeout' | 'voluntary' | null; ended_at: string | null; correct_count: number; incorrect_count: number; unanswered_count: number; elapsed_seconds: number; mapping_version: string; official_classifier_verified: false }
export interface ExamAttempt extends ServerRun { exam: ExamState }
export interface ExamOptions { categories: { code: CategoryCode; groups: Record<string, number>; unassigned: number; available: boolean }[]; quotas: Record<string, number>; duration_seconds: number; maximum_errors: number; mapping_version: string; official_classifier_verified: false; notice: string }
export interface ExamHistoryItem { run_id: string; category_code: CategoryCode; status: ExamState['status']; finish_reason: ExamState['finish_reason']; correct_count: number; incorrect_count: number; unanswered_count: number; elapsed_seconds: number; started_at: string; ended_at: string | null }
