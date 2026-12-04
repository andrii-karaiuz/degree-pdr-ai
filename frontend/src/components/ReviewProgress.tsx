import type { ReviewProgressData } from '../types';

export const REVIEW_PROGRESS_MIN = 10;

export function ReviewProgress({progress,answered,topicReview=false}:{progress:ReviewProgressData;answered:number;topicReview?:boolean}){
  if(progress.total<REVIEW_PROGRESS_MIN)return null;
  return <div className="review-progress">
    <div className="review-progress-label">{topicReview?'Усе повторення теми: ':'Виконано '}{answered} із {progress.total}</div>
    <div className="progress-track" role="progressbar" aria-label={topicReview?'Прогрес повторення теми':'Прогрес заняття'} aria-valuemin={0}
      aria-valuemax={progress.total} aria-valuenow={answered}>
      <span style={{width:`${answered/progress.total*100}%`}}/>
    </div>
  </div>;
}
