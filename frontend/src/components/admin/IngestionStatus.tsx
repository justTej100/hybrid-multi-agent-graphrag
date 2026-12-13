import type { Document } from '../../types';
import { readingLines } from './readAgain';

function Bar({ done, total, label }: { done: number; total: number; label: string }) {
  return (
    <div className="ingest-stage">
      <span>{label}</span>
      <div className="ingest-bar" role="progressbar" aria-label={label} aria-valuemin={0} aria-valuemax={total} aria-valuenow={done}>
        <div style={{ width: `${total ? (100 * done) / total : 0}%` }} />
      </div>
    </div>
  );
}

type Props = {
  doc: Document;
  busy: boolean;
  onContinue: (action: 'retry' | 'resume') => void;
};

/** How far a book has got, what failed, and the buttons to carry on. Shows little once a book is simply done. */
export default function IngestionStatus({ doc, busy, onContinue }: Props) {
  const state = doc.ingestion;
  if (!state) return doc.error_message ? <p className="ingest-problem">{doc.error_message}</p> : null;
  const working = state.embed_left > 0 || state.graph_left > 0;
  const shown = state.failed_pages.slice(0, 12);

  return (
    <div className="ingest">
      {state.embed_left > 0 && doc.status !== 'error' && (
        <Bar done={state.embedded} total={state.pages} label={`${doc.status === 'ready' ? 'Searchable, updating pages' : 'Making it searchable'}: ${state.embedded} of ${state.pages} pages`} />
      )}
      {state.embed_left === 0 && state.graph_left > 0 && (
        <Bar
          done={state.graph_built}
          total={state.pages}
          label={`Searchable, building graph: ${state.graph_built} of ${state.pages} pages`}
        />
      )}
      {readingLines(doc.extraction).map((line) => <p key={line}>{line}</p>)}
      {doc.error_message && <p className="ingest-problem">{doc.error_message}</p>}
      {doc.ingest_note && <p>{doc.ingest_note}</p>}
      {working && !doc.ingest_note && !state.active && doc.status !== 'error' && <p>Waiting for a worker to start.</p>}
      {state.graph_not_built > 0 && (
        <p>
          No concept graph for {state.graph_not_built} page{state.graph_not_built === 1 ? '' : 's'}: no model was set up where the
          book was processed. Search works without it.
        </p>
      )}
      {working && state.graph_free > 0 && <p>The graph is built with text rules, not a model (GRAPH_BUILDER=free).</p>}
      {state.failed > 0 && (
        <details className="ingest-problem">
          <summary>{state.failed} page{state.failed === 1 ? '' : 's'} failed. The rest of the book works.</summary>
          <ul>
            {shown.map((page) => (
              <li key={page.page_number}>
                Page {page.page_number}, {page.step === 'graph' ? 'building the graph' : 'making it searchable'}: {page.error ?? 'unknown error'}
              </li>
            ))}
            {state.failed_pages.length > shown.length && <li>and {state.failed_pages.length - shown.length} more</li>}
          </ul>
        </details>
      )}
      {(state.failed > 0 || doc.status === 'error' || state.graph_not_built > 0 || (working && !state.active)) && (
        <div className="ingest-actions">
          {(state.failed > 0 || doc.status === 'error') && (
            <button type="button" className="btn btn-ghost" disabled={busy} onClick={() => onContinue('retry')}>
              {state.failed > 0 ? 'Retry failed pages' : 'Retry'}
            </button>
          )}
          {working && !state.active && doc.status !== 'error' && (
            <button type="button" className="btn btn-ghost" disabled={busy} onClick={() => onContinue('resume')}>Resume</button>
          )}
          {!working && state.graph_not_built > 0 && (
            <button type="button" className="btn btn-ghost" disabled={busy} onClick={() => onContinue('resume')}>Build graph</button>
          )}
        </div>
      )}
    </div>
  );
}
