import { useState } from 'react';
import type { Figure } from '../types';
import MathText from './MathText';
import { figureUrl } from './figureUrl';
import { splitMath } from './splitMath';

const SHOWN_AT_FIRST = 3;
const KIND = { figure: 'Figure', table: 'Table', equation: 'Equation' };

/** A caption as an attribute can hold it: formulas without their delimiters. */
const altText = (caption: string) =>
  splitMath(caption)
    .map((part) => (typeof part === 'string' ? part : part.tex))
    .join('');

type OpenPage = (documentId: string, page: number) => void;
type Props = {
  figures?: Figure[] | null;
  onOpenPage?: OpenPage;
  /** Whether this person may open a book. Left out, every figure gets the button. */
  canOpen?: (documentId: string) => boolean;
};

function FigureCard({ figure, onOpenPage }: { figure: Figure; onOpenPage?: OpenPage }) {
  const [failed, setFailed] = useState(false);
  const name = `${KIND[figure.kind] ?? 'Figure'} from page ${figure.page_number}`;
  return (
    <figure className="figure-card">
      {failed ? (
        <p className="figure-missing">The image could not be loaded.</p>
      ) : (
        <img
          src={figureUrl(figure.document_id, figure.id)}
          alt={figure.caption ? altText(figure.caption) : name}
          width={figure.width || undefined}
          height={figure.height || undefined}
          loading="lazy"
          decoding="async"
          onError={() => setFailed(true)}
        />
      )}
      <figcaption>
        <span>{figure.caption ? <MathText text={figure.caption} inline /> : name}</span>
        {onOpenPage && (
          <button type="button" className="cite-chip" onClick={() => onOpenPage(figure.document_id, figure.page_number)}>
            Open page {figure.page_number}
          </button>
        )}
      </figcaption>
    </figure>
  );
}

/** Figures, tables and equation crops from the books, each with a way to its page. Renders nothing for none. */
export default function FigureList({ figures, onOpenPage, canOpen = () => true }: Props) {
  const [expanded, setExpanded] = useState(false);
  if (!figures?.length) return null;
  const shown = expanded ? figures : figures.slice(0, SHOWN_AT_FIRST);
  return (
    <div className="figure-list">
      {shown.map((figure) => (
        <FigureCard key={figure.id} figure={figure} onOpenPage={canOpen(figure.document_id) ? onOpenPage : undefined} />
      ))}
      {shown.length < figures.length && (
        <button type="button" className="btn btn-ghost" onClick={() => setExpanded(true)}>
          Show {figures.length - shown.length} more
        </button>
      )}
    </div>
  );
}
