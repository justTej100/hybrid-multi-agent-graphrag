import type { StudyResponse } from '../../types';

export type Deck<T> = {
  items: T[];
  /** Why there is nothing to show: not covered, or nothing reliable. Empty when there are items. */
  message: string;
  /** The checker could not confirm everything in the deck. */
  unsure: boolean;
};

/** The questions or cards of a reply. When there are none, the reply's own words say why. */
export function readDeck<T>(response: StudyResponse, key: 'questions' | 'items', usable: (item: T) => boolean): Deck<T> {
  const raw = response.structured?.[key];
  const items = (Array.isArray(raw) ? (raw as T[]) : []).filter((item) => item && usable(item));
  if (items.length > 0) return { items, message: '', unsure: !response.eval.passed };
  const said = response.brief.trim();
  // A reply that is not a sentence is the deck itself, in a form this page cannot use.
  const message = said && !said.startsWith('{') ? said : 'Nothing usable came back. Try again.';
  return { items, message, unsure: false };
}

export const UNSURE = 'Not everything here could be confirmed in your books. Check it against the pages.';
