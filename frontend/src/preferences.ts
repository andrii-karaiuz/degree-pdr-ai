import type { CategoryCode } from './types';
export interface Preferences {categories:CategoryCode[];question_count:'10'|'20'|'all';auto_advance:boolean;sound_enabled:boolean;color_scheme:'light'|'dark'|'system';text_size:'small'|'standard'|'large';revision:number;initialized:boolean}
export const DEFAULT_PREFERENCES:Preferences={categories:[],question_count:'20',auto_advance:false,sound_enabled:false,color_scheme:'system',text_size:'standard',revision:0,initialized:false};
export const WEB_DEFAULT_PREFERENCES:Preferences={...DEFAULT_PREFERENCES,auto_advance:true};
export interface ProgressStatistics {overall:{answered_unique:number;correct_unique:number;correct_answers:number;incorrect_answers:number;bookmarked:number;completed_exams:number};selected_categories:CategoryCode[];selected:(ProgressStatistics['overall']&{total_questions:number;progress_percent:number})|null}
export type ResetScope='tests'|'bookmarks'|'exams'|'all';
export type ResetKey=ResetScope|'tests+bookmarks'|'tests+exams'|'bookmarks+exams'|'tests+bookmarks+exams';
export interface ResetPreview {answers:number;questions:number;test_answers:number;exam_answers:number;training_sessions:number;exam_sessions:number;bookmarks:number;theory_bookmarks:number;reading_progress:number}
export interface ResetStatus {active_sessions:{id:string;mode:'practice'|'exam';run_type:string;started_at:string;answers:number}[];preview:ResetPreview}
export interface ClearPreparation {confirmation_token:string;scope:ResetKey;expires_at:string;preview:ResetPreview;preserved:string[]}
export interface ClearResult {cleared:boolean;scope:ResetKey;removed:Record<string,number>;preserved:string[];preferences:Preferences;repeated?:boolean}
