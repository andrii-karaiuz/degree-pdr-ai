import { AlertCircle, Bookmark, Check, CheckCircle2, LoaderCircle, RotateCcw, X } from 'lucide-react';
import { useState } from 'react';
import { safeImageUrl } from '../api';
import type { AnswerResult, Question } from '../types';

export function QuestionCard({ question, result, pending, onAnswer, onBookmark, bookmarkPending = false, titleId = 'question-title' }: { question: Question; result?: AnswerResult; pending: number | null; onAnswer: (ordinal: number) => void; onBookmark?: () => void; bookmarkPending?: boolean; titleId?: string }) {
  const [imageStates, setImageStates] = useState<Record<number, 'ready' | 'error'>>({}); const [attempt, setAttempt] = useState(0);
  const imagesReady = question.images.every(i => imageStates[i.id] === 'ready');
  function retryImages() { setImageStates({}); setAttempt(n => n + 1); }
  return <article className="question-card"><div className="question-toolbar"><span className="question-source">ЗАПИТАННЯ {question.source_key}</span>{onBookmark && <button className={`bookmark-button${question.bookmarked ? ' saved' : ''}`} aria-label={question.bookmarked ? 'Прибрати зі збережених' : 'Зберегти запитання'} aria-pressed={!!question.bookmarked} disabled={bookmarkPending} onClick={onBookmark}><Bookmark size={21} fill={question.bookmarked ? 'currentColor' : 'none'} /></button>}</div><h2 id={titleId} tabIndex={-1}>{question.body}</h2>
    {!!question.images.length && <div className="question-images">{question.images.map(image => <figure key={`${image.id}-${attempt}`}><img src={safeImageUrl(image.url) + (attempt ? `?retry=${attempt}` : '')} alt={`Ілюстрація ${image.ordinal} до запитання ${question.source_key}`} onLoad={() => setImageStates(s => ({ ...s, [image.id]: 'ready' }))} onError={() => setImageStates(s => ({ ...s, [image.id]: 'error' }))} />{imageStates[image.id] === 'error' && <div className="image-error" role="alert"><AlertCircle size={20} /><span>Не вдалося завантажити ілюстрацію.</span><button className="text-button" onClick={retryImages}><RotateCcw size={15} /> Спробувати ще раз</button></div>}</figure>)}</div>}
    <div className="answer-caption">Оберіть одну відповідь{pending !== null && <span role="status"><LoaderCircle size={15} className="spin" /> Перевіряємо…</span>}{!imagesReady && !Object.values(imageStates).includes('error') && <span role="status">Завантажуємо ілюстрації…</span>}</div>
    <div className="answer-options">{question.options.map(option => {
      const correct = !!result && option.ordinal === result.correct_ordinal;
      const wrong = !!result && option.ordinal === result.selected_ordinal && !result.is_correct;
      const selected = result?.selected_ordinal === option.ordinal || pending === option.ordinal;
      return <button key={option.ordinal} className={`answer-option ${correct ? 'correct' : wrong ? 'incorrect' : selected ? 'pending' : ''}`} disabled={!!result || pending !== null || !imagesReady} aria-pressed={selected} onClick={() => onAnswer(option.ordinal)}><span className="option-number">{correct ? <Check size={18} /> : wrong ? <X size={18} /> : option.ordinal}</span><span className="option-text">{option.body}</span>{correct && <span className="answer-state"><Check size={17} /><span className="sr-only">Правильна відповідь</span></span>}{wrong && <span className="answer-state"><X size={17} /><span className="sr-only">Ваша відповідь неправильна</span></span>}</button>;
    })}</div>
    {result && <div className={`answer-feedback ${result.is_correct ? 'success' : 'failure'}`} role="status">{result.is_correct ? <CheckCircle2 size={22} /> : <AlertCircle size={22} />}<div><strong>{result.is_correct ? 'Правильно! Так тримати.' : 'Цього разу — помилка'}</strong><p>{result.correct_ordinal===undefined?'Правильні варіанти будуть доступні після завершення іспиту.':result.is_correct ? 'Можете переходити до наступного запитання.' : 'Правильну відповідь виділено зеленим. Розберіться з нею та продовжуйте.'}</p></div></div>}
  </article>;
}
