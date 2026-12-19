import type { StudyResponse } from '../../types';

export type Deck<T> = {
  items: T[];
  message: string;
  unsure: boolean;
};

export function readDeck<T>(response: StudyResponse, key: 'questions' | 'items', usable: (item: T) => boolean): Deck<T> {
  const raw = response.structured?.[key];
  const items = (Array.isArray(raw) ? (raw as T[]) : []).filter((item) => item && usable(item));
  if (items.length > 0) return { items, message: '', unsure: !response.eval.passed };
  const said = response.brief.trim();
  const message = said && !said.startsWith('{') ? said : 'Nothing usable came back. Try again.';
  return { items, message, unsure: false };
}

export const UNSURE = 'Not everything here could be confirmed in your books. Check it against the pages.';
