import { useCallback, useEffect, useState } from 'react';
import { categoryQuery, personal } from '../api';
import type { ProgressStatistics } from '../preferences';
import type { CategoryCode } from '../types';

export function useProgressStatistics(categories: CategoryCode[], revision: number, enabled: boolean, owner: string) {
  const [result, setResult] = useState<{ key: string; data: ProgressStatistics }>();
  const [error, setError] = useState('');
  const [retry, setRetry] = useState(0);
  const query = categoryQuery(categories);
  const key = JSON.stringify([owner, query]);
  const reload = useCallback(() => setRetry(value => value + 1), []);

  useEffect(() => {
    if (!enabled) return;
    const controller = new AbortController();
    setError('');
    void personal<ProgressStatistics>('/api/me/statistics?' + query, { signal: controller.signal })
      .then(data => { if (!controller.signal.aborted) setResult({ key, data }); })
      .catch(failure => { if (!controller.signal.aborted) setError((failure as Error).message); });
    return () => controller.abort();
  }, [key, query, revision, enabled, retry]);

  return { data: enabled && result?.key === key ? result.data : null, error, reload };
}

export function questionProgress(stats: ProgressStatistics | null) {
  const selected = stats?.selected;
  if (!selected || selected.total_questions <= 0) return 0;
  return selected.progress_percent;
}
