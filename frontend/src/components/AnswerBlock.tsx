import ReactMarkdown from 'react-markdown';
import { extractCitations, findSource } from '../api';
import type { Source } from '../types';

type Props = {
  text: string;
  sources: Source[];
  onOpenPage?: (documentId: string, page: number) => void;
  citationErrors?: string[];
};

export default function AnswerBlock({ text, sources, onOpenPage, citationErrors }: Props) {
  const citations = extractCitations(text);

  return (
    <div>
      <div className="answer-md">
        <ReactMarkdown>{text}</ReactMarkdown>
      </div>
      {citations.length > 0 && onOpenPage && (
        <div style={{ marginTop: '0.5rem' }}>
          {citations.map((citation) => {
            const source = findSource(sources, citation);
            if (!source) return null;
            const key = `${citation.label ?? ''}:${citation.page}`;
            return (
              <button
                key={key}
                type="button"
                className="cite-chip"
                title={source.document_title}
                onClick={() => onOpenPage(source.document_id, citation.page)}
              >
                {citation.label ? `${citation.label} · ` : ''}p{citation.page}
              </button>
            );
          })}
        </div>
      )}
      {citationErrors && citationErrors.length > 0 && (
        <div className="warn-banner">{citationErrors.join(' ')}</div>
      )}
    </div>
  );
}
