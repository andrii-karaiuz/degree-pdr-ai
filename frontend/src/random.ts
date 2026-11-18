import type { QuestionFilter, Topic } from './types';

// A question belongs to exactly one topic; the API has already scoped the union
// of selected categories, so summing these disjoint counts does not duplicate it.
export function randomPool(topics: Topic[]): Topic {
  const filters: QuestionFilter[] = ['all', 'new', 'mistakes', 'correct', 'saved'];
  const filterCounts = topics.every(topic => topic.filter_counts) ? Object.fromEntries(filters.map(filter => [filter, topics.reduce((sum, topic) => sum + topic.filter_counts![filter], 0)])) as Record<QuestionFilter, number> : undefined;
  return { id: 0, code: '', title: 'Випадкові питання', question_count: topics.reduce((sum, topic) => sum + topic.question_count, 0), filter_counts: filterCounts };
}
