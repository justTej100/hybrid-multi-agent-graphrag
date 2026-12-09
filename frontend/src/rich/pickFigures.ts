import type { Citation } from '../api';
import type { Figure, Source } from '../types';

/**
 * The figures worth showing with an answer: those on the pages it cites, or, when the
 * cited pages have none, those on any of its sources. Each figure appears once.
 */
export function pickFigures(sources: Source[], citations: Citation[]): Figure[] {
  const cited = (figure: Figure, source: Source) =>
    citations.some((c) => c.page === figure.page_number && (!c.label || c.label === source.book_label));
  const all = new Map<string, Figure>();
  const onCitedPages = new Map<string, Figure>();
  for (const source of sources) {
    for (const figure of source.figures ?? []) {
      all.set(figure.id, figure);
      if (cited(figure, source)) onCitedPages.set(figure.id, figure);
    }
  }
  return [...(onCitedPages.size ? onCitedPages : all).values()];
}
