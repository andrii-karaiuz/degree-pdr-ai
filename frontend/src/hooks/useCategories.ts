import { useState } from 'react';
import { CATEGORY_CODES } from '../types';
import type { CategoryCode } from '../types';

export const CATEGORY_STORAGE_KEY = 'pdr:categories:v1';
export function normalizeCategories(value: unknown): CategoryCode[] {
  if (!Array.isArray(value) || value.some(c => !CATEGORY_CODES.includes(c))) throw Error('Invalid category selection');
  return CATEGORY_CODES.filter(code => value.includes(code));
}
function load() {
  try { const raw = localStorage.getItem(CATEGORY_STORAGE_KEY); return { codes: raw ? normalizeCategories(JSON.parse(raw)) : [], warning: '' }; }
  catch { return { codes: [], warning: 'Не вдалося прочитати збережені категорії. Оберіть категорії перед початком тренування.' }; }
}
export function useCategories() {
  const [selection, setSelection] = useState(load);
  function save(codes: CategoryCode[]) {
    const normalized = normalizeCategories(codes); let warning = '';
    try { localStorage.setItem(CATEGORY_STORAGE_KEY, JSON.stringify(normalized)); }
    catch { warning = 'Вибір застосовано лише до цієї сторінки: браузер не дозволив зберегти його між перезапусками.'; }
    setSelection({ codes: normalized, warning });
  }
  return { categories: selection.codes, storageWarning: selection.warning, save };
}
