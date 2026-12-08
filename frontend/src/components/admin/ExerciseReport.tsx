import { useCallback, useEffect, useState } from 'react';
import { decideSolution, getMatchReport, matchExercises, setManualFor } from '../../api';
import { flow } from '../../exerciseText';
import type { Document, MatchReport, MatchedExercise, SolutionDecision } from '../../types';

const names = (pairs: [number, number][]) => pairs.map(([chapter, number]) => `${chapter}.${number}`).join(', ');

function state(item: MatchedExercise): string {
  if (item.solution === null) return item.locked ? 'No solution (your decision)' : 'No solution found';
  if (item.pointer) return 'Only says where to look, so students do not get it';
  if (item.held) return 'Very long, maybe two things run together. Students get it once you say it is right';
  return item.locked ? 'Matched (your decision)' : 'Matched';
}

type RowProps = { item: MatchedExercise; busy: boolean; onDecide: (decision: SolutionDecision) => void };

function Row({ item, busy, onDecide }: RowProps) {
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState('');
  const [page, setPage] = useState('');
  const button = (label: string, onClick: () => void) => (
    <button type="button" className="btn btn-ghost" disabled={busy} onClick={onClick}>{label}</button>
  );
  return (
    <li className="match-row">
      <div className="exercise-head">
        <span>{item.chapter}.{item.number}</span>
        <span className="doc-meta">{state(item)}</span>
      </div>
      <p className="exercise-text">{flow(item.question)} <span className="doc-meta">p{item.page_number}</span></p>
      {item.solution !== null && (
        <p className="exercise-text exercise-solution">{flow(item.solution)} <span className="doc-meta">p{item.solution_page}</span></p>
      )}
      {editing ? (
        <form
          onSubmit={(event) => {
            event.preventDefault();
            onDecide({ action: 'set', text, page_number: Number(page) });
            setEditing(false);
          }}
        >
          <textarea className="upload-description" aria-label="Solution" rows={4} value={text} onChange={(event) => setText(event.target.value)} />
          <div className="exercise-actions">
            <input
              className="upload-input match-page"
              type="number"
              min={1}
              aria-label="Page of the solution"
              placeholder="Page"
              value={page}
              onChange={(event) => setPage(event.target.value)}
            />
            <button type="submit" className="btn btn-primary" disabled={busy || !text.trim() || !Number(page)}>Save</button>
            {button('Cancel', () => setEditing(false))}
          </div>
        </form>
      ) : (
        <div className="exercise-actions">
          {item.held && item.solution !== null && button('It is right', () => onDecide({ action: 'keep' }))}
          {button(item.solution === null ? 'Add solution' : 'Correct', () => {
            setText(item.solution ?? '');
            setPage(String(item.solution_page ?? ''));
            setEditing(true);
          })}
          {item.solution !== null && button('Remove solution', () => onDecide({ action: 'remove' }))}
          {item.locked && button('Undo my change', () => onDecide({ action: 'undo' }))}
        </div>
      )}
    </li>
  );
}

type Props = { doc: Document; books: Document[]; onChanged: () => void; onClose: () => void };

/** What matching a book's exercises found, and a way to correct it. */
export default function ExerciseReport({ doc, books, onChanged, onClose }: Props) {
  const [report, setReport] = useState<MatchReport | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const load = useCallback(
    () => getMatchReport(doc.id).then(setReport).catch((err) => setError(err instanceof Error ? err.message : 'Could not load the report')),
    [doc.id],
  );
  useEffect(() => {
    void load();
  }, [load, doc.exercises?.waiting, doc.exercises?.matched]);

  const act = async (action: () => Promise<unknown>) => {
    setBusy(true);
    setError('');
    try {
      await action();
      await load();
      onChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'That did not work');
    } finally {
      setBusy(false);
    }
  };

  const never = report && !doc.exercises;
  return (
    <section className="panel book-pages" aria-label={`Exercises of ${doc.title}`}>
      <p className="section-label">Exercises of {doc.title}</p>
      <p className="page-sub">
        An exercise and its solution belong together when chapter and number agree. Whatever is unclear stays without a solution, and
        only exercises with one are given to students.
      </p>
      {error && <p className="login-error" role="alert">{error}</p>}
      {!report && !error && <p className="loading">Loading…</p>}
      {report && (
        <>
          {never && <p>This book has not been matched yet.</p>}
          {report.waiting && <p role="status">Matching is waiting for a worker. This is the last result.</p>}
          {report.error && <p className="ingest-problem">{report.error}</p>}
          {report.warnings.map((warning) => <p key={warning} className="ingest-problem">{warning}</p>)}
          {report.duplicates.length > 0 && <p>Number not clear, left without a solution: {names(report.duplicates)}</p>}
          {report.orphans.length > 0 && <p>Solutions without an exercise: {names(report.orphans)}</p>}
          {report.gaps.length > 0 && <p>Numbers that jumped, read as text: {names(report.gaps)}</p>}
          {report.manuals.length > 0 && <p>Solution manual: {report.manuals.map((manual) => manual.title).join(', ')}</p>}
          <div className="exercise-actions">
            <button type="button" className="btn btn-ghost" disabled={busy} onClick={() => void act(() => matchExercises(doc.id))}>
              {never ? 'Match exercises' : 'Match again'}
            </button>
            {report.warnings.some((warning) => warning.includes('was not used')) && (
              <button type="button" className="btn btn-ghost" disabled={busy} onClick={() => void act(() => matchExercises(doc.id, true))}>
                Use the manual anyway
              </button>
            )}
            <button type="button" className="btn btn-ghost" onClick={onClose}>Close</button>
          </div>
          {report.chapters.length > 0 && (
            <table className="admin-table match-table">
              <thead>
                <tr><th>Chapter</th><th>Found</th><th>Matched</th><th>Pointer only</th><th>Without a solution</th></tr>
              </thead>
              <tbody>
                {report.chapters.map((row) => (
                  <tr key={row.chapter}>
                    <td>{row.chapter}</td><td>{row.found}</td><td>{row.matched}</td><td>{row.pointers}</td>
                    <td>{row.unmatched.join(', ') || 'None'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {report.chapters.map(({ chapter }) => (
            <details key={chapter} className="match-chapter">
              <summary>Check chapter {chapter}</summary>
              <ul>
                {report.exercises
                  .filter((item) => item.chapter === chapter)
                  .map((item) => (
                    <Row key={item.id} item={item} busy={busy} onDecide={(decision) => void act(() => decideSolution(item.id, decision))} />
                  ))}
              </ul>
            </details>
          ))}
          {report.manuals.length === 0 && books.length > 0 && (
            <label className="doc-meta match-manual">
              Is this PDF only solutions? Make it the solution manual of{' '}
              <select
                value=""
                disabled={busy}
                onChange={(event) => {
                  const book = event.target.value;
                  void act(async () => {
                    await setManualFor(doc.id, book);
                    onClose();
                  });
                }}
              >
                <option value="">Choose a book…</option>
                {books.map((book) => <option key={book.id} value={book.id}>{book.title}</option>)}
              </select>
            </label>
          )}
        </>
      )}
    </section>
  );
}
