import { useState, type ReactNode } from 'react';
import { getSolution } from '../../api';
import { flow } from '../../exerciseText';
import MathText from '../../rich/MathText';
import type { Exercise, Solution } from '../../types';

type Props = {
  exercise: Exercise;
  /** Whether this person may open the book's PDF. */
  canOpen: boolean;
  onOpenPage: (documentId: string, page: number, title: string) => void;
  children?: ReactNode;
};

/** One exercise from a book. The solution is fetched when asked for, and not before. */
export default function ExerciseCard({ exercise, canOpen, onOpenPage, children }: Props) {
  const [solution, setSolution] = useState<Solution | null>(null);
  const [shown, setShown] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  async function toggle() {
    if (solution) return setShown(!shown);
    setBusy(true);
    setError('');
    try {
      setSolution(await getSolution(exercise.id));
      setShown(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'The solution could not be loaded');
    } finally {
      setBusy(false);
    }
  }

  const page = (label: string, documentId: string, number: number, title: string, open: boolean) =>
    open ? (
      <button type="button" className="cite-chip" onClick={() => onOpenPage(documentId, number, title)}>{label} p{number}</button>
    ) : (
      <span className="doc-meta">{label} p{number}</span>
    );

  return (
    <article className="flashcard exercise" aria-label={`Exercise ${exercise.chapter}.${exercise.number}`}>
      <div className="exercise-head">
        <span>Exercise {exercise.chapter}.{exercise.number}</span>
        {page('Question', exercise.document_id, exercise.page_number, exercise.document_title, canOpen)}
      </div>
      <p className="exercise-text exercise-question"><MathText text={flow(exercise.question)} /></p>
      {shown && solution && (
        <div className="exercise-solution">
          <div className="exercise-head">
            <span>Solution</span>
            {page('Printed on', solution.document_id, solution.page_number, solution.document_title ?? 'Solution', solution.can_open)}
          </div>
          <p className="exercise-text"><MathText text={flow(solution.solution)} /></p>
        </div>
      )}
      {error && <p className="login-error" role="alert">{error}</p>}
      <div className="exercise-actions">
        <button type="button" className="btn btn-ghost" disabled={busy} aria-expanded={shown} onClick={() => void toggle()}>
          {busy ? 'Loading…' : shown ? 'Hide solution' : 'Show solution'}
        </button>
        {children}
      </div>
    </article>
  );
}
