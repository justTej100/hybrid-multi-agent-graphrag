import { useCallback, useEffect, useMemo, useState } from 'react';
import { Link, useLocation, useSearchParams } from 'react-router-dom';
import { getConcept, getGraph, type ConceptDetail, type GraphView } from '../api';
import GraphCanvas from '../components/GraphCanvas';
import PdfViewer from '../components/PdfViewer';
import { useMe } from '../me';
import FigureList from '../rich/FigureList';
import MathText from '../rich/MathText';
import { signInUrl } from '../signIn';

function relationshipLabel(relationship: string): string {
  return relationship.toLowerCase().replace(/_/g, ' ');
}

export default function GraphPage() {
  const me = useMe();
  const [graph, setGraph] = useState<GraphView | null>(null);
  const [error, setError] = useState('');
  const [query, setQuery] = useState('');
  // The open concept is in the address, so signing in, a reload and a shared link all keep it.
  const signIn = signInUrl(useLocation());
  const [params, setParams] = useSearchParams();
  const selected = params.get('concept');
  const setSelected = useCallback(
    (key: string | null) => setParams(key ? { concept: key } : {}, { replace: true }),
    [setParams],
  );
  const [concept, setConcept] = useState<ConceptDetail | null>(null);
  const [conceptError, setConceptError] = useState('');
  const [loadingConcept, setLoadingConcept] = useState(false);
  const [pdf, setPdf] = useState<{ documentId: string; page: number } | null>(null);

  // Escape closes the concept panel.
  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (event.key === 'Escape') setSelected(null);
    }
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [setSelected]);

  useEffect(() => {
    getGraph()
      .then(setGraph)
      .catch((err) => setError(err instanceof Error ? err.message : 'Could not load the graph'));
  }, []);

  useEffect(() => {
    if (!selected) {
      setConcept(null);
      return;
    }
    let cancelled = false;
    setLoadingConcept(true);
    setConceptError('');
    setPdf(null);
    getConcept(selected)
      .then((detail) => {
        if (!cancelled) setConcept(detail);
      })
      .catch((err) => {
        if (!cancelled) setConceptError(err instanceof Error ? err.message : 'Could not load this concept');
      })
      .finally(() => {
        if (!cancelled) setLoadingConcept(false);
      });
    return () => {
      cancelled = true;
    };
  }, [selected]);

  const nodes = graph?.nodes ?? [];
  const edges = graph?.edges ?? [];
  const matches = useMemo(() => {
    const needle = query.trim().toLowerCase();
    if (!needle) return [];
    return nodes.filter((node) => node.name.toLowerCase().includes(needle)).slice(0, 8);
  }, [nodes, query]);

  const shown = nodes.length;
  const total = graph?.totals?.entities ?? shown;

  return (
    <div className="graph-page">
      {shown > 0 && <GraphCanvas nodes={nodes} edges={edges} selected={selected} query={query} onSelect={setSelected} />}

      <div className="graph-top">
        <div className="graph-search">
          <input
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Find a concept"
            aria-label="Find a concept"
          />
          {matches.length > 0 && (
            <ul className="graph-search-results">
              {matches.map((node) => (
                <li key={node.key}>
                  <button
                    type="button"
                    onClick={() => {
                      setSelected(node.key);
                      setQuery('');
                    }}
                  >
                    {node.name}
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
        {shown > 0 && (
          <p className="graph-caption">
            {total > shown ? `The ${shown} most-mentioned of ${total} concepts` : `${shown} concepts`}. Bigger circles
            appear on more pages; lines are relationships the books state.
          </p>
        )}
      </div>

      {(error || (graph && (!graph.enabled || shown === 0))) && (
        <div className="graph-message">
          {error && <p className="upload-msg" style={{ color: 'var(--danger)' }}>{error}</p>}
          {graph && !graph.enabled && <p className="empty">The graph needs a database. Set DATABASE_URL.</p>}
          {graph?.enabled && shown === 0 && <p className="empty">No concepts yet. They appear once a book is uploaded.</p>}
        </div>
      )}

      {!selected && shown > 0 && (
        <p className="graph-hint">
          Click a concept · scroll or press + and − to zoom · drag to pan
          {!me && (
            <>
              {' · '}
              <a href={signIn}>Sign in</a> to study them with the tutor
            </>
          )}
        </p>
      )}

      {selected && (
        <aside className="panel graph-detail" aria-label="Concept">
          <button type="button" className="graph-detail-close" aria-label="Close (Esc)" title="Close (Esc)" onClick={() => setSelected(null)}>
            ×
          </button>
          {loadingConcept && <p className="empty">Loading…</p>}
          {conceptError && <p className="upload-msg" style={{ color: 'var(--danger)' }}>{conceptError}</p>}
          {concept && !loadingConcept && (
            <div className="concept">
              <div className="section-label">{concept.type || 'concept'}</div>
              <h2 className="concept-name">{concept.name}</h2>
              {concept.description && <p className="concept-description"><MathText text={concept.description} /></p>}
              <p className="concept-meta">
                On {concept.mention_count} page{concept.mention_count === 1 ? '' : 's'} in{' '}
                {concept.books.map((book) => book.title || 'Untitled').join(', ')}
              </p>

              {concept.excerpts.length > 0 && (
                <div className="concept-section">
                  <div className="section-label">From the books</div>
                  {concept.excerpts.map((item) => (
                    <figure key={`${item.book_id}-${item.page_number}`} className="concept-excerpt">
                      <blockquote><MathText text={item.text} /></blockquote>
                      <figcaption>
                        {item.book_title || 'Untitled'}, p{item.page_number}
                        {item.can_open_pdf && (
                          <button
                            type="button"
                            className="cite-chip"
                            onClick={() => setPdf({ documentId: item.book_id, page: item.page_number })}
                          >
                            Open page
                          </button>
                        )}
                      </figcaption>
                    </figure>
                  ))}
                </div>
              )}

              <FigureList
                figures={concept.figures}
                onOpenPage={
                  concept.excerpts.some((item) => item.can_open_pdf)
                    ? (documentId, page) => setPdf({ documentId, page })
                    : undefined
                }
              />

              {concept.links.length > 0 && (
                <div className="concept-section">
                  <div className="section-label">Connected concepts</div>
                  <ul className="concept-links">
                    {concept.links.map((link) => (
                      <li key={`${link.direction}-${link.relationship}-${link.key}`}>
                        <span className="graph-rel">
                          {link.direction === 'out'
                            ? relationshipLabel(link.relationship)
                            : `${relationshipLabel(link.relationship)} (from)`}
                        </span>{' '}
                        <button type="button" className="concept-link" onClick={() => setSelected(link.key)}>
                          {link.name}
                        </button>
                        {link.evidence && <p className="source-excerpt"><MathText text={link.evidence} inline /></p>}
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              {pdf && (
                <div className="concept-section">
                  <PdfViewer documentId={pdf.documentId} page={pdf.page} onPageChange={(page) => setPdf({ ...pdf, page })} />
                </div>
              )}

              {me ? (
                <Link className="btn btn-primary concept-study" to={`/tutor?q=${encodeURIComponent(`Teach me ${concept.name}`)}`}>
                  Study this concept
                </Link>
              ) : (
                <p className="graph-cta">
                  <a href={signIn}>Sign in</a> to be quizzed on {concept.name}.
                </p>
              )}
            </div>
          )}
        </aside>
      )}
    </div>
  );
}
