import { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { listDocuments, listExercises } from '../../api';
import { useMe } from '../../me';
import type { Document, Exercise } from '../../types';
import PdfViewer from '../PdfViewer';
import ExerciseCard from './ExerciseCard';

/** The books' own exercises, a chapter at a time. */
export default function PracticeTab() {
  const me = useMe();
  const [exercises, setExercises] = useState<Exercise[] | null>(null);
  const [docs, setDocs] = useState<Document[]>([]);
  const [bookId, setBookId] = useState('');
  const [chapter, setChapter] = useState(0);
  const [error, setError] = useState('');
  const [pdf, setPdf] = useState<{ id: string; page: number; title: string } | null>(null);

  useEffect(() => {
    listDocuments().then(setDocs).catch(() => setDocs([]));
    listExercises()
      .then(setExercises)
      .catch((err) => setError(err instanceof Error ? err.message : 'The exercises could not be loaded'));
  }, []);

  const books = useMemo(() => [...new Map((exercises ?? []).map((item) => [item.document_id, item.document_title]))], [exercises]);
  const book = books.some(([id]) => id === bookId) ? bookId : (books[0]?.[0] ?? '');
  const ofBook = (exercises ?? []).filter((item) => item.document_id === book);
  const chapters = [...new Set(ofBook.map((item) => item.chapter))];
  const current = chapters.includes(chapter) ? chapter : chapters[0];
  const canOpen = Boolean(me?.is_admin || docs.find((doc) => doc.id === book)?.shared);

  return (
    <div className="study-grid">
      <div className="study-col">
        {error && <p className="login-error" role="alert">{error}</p>}
        {!exercises && !error && <p className="loading">Loading…</p>}
        {exercises?.length === 0 && <p className="empty">No exercises yet. They appear when a book has exercises with printed solutions.</p>}
        {books.length > 0 && (
          <div className="scope-row">
            <select aria-label="Book" value={book} onChange={(event) => setBookId(event.target.value)}>
              {books.map(([id, title]) => <option key={id} value={id}>{title}</option>)}
            </select>
            <select aria-label="Chapter" value={current} onChange={(event) => setChapter(Number(event.target.value))}>
              {chapters.map((number) => <option key={number} value={number}>Chapter {number}</option>)}
            </select>
          </div>
        )}
        {ofBook
          .filter((item) => item.chapter === current)
          .map((item) => (
            <ExerciseCard
              key={item.id}
              exercise={item}
              canOpen={canOpen}
              onOpenPage={(id, page, title) => setPdf({ id, page, title })}
            >
              <Link className="btn btn-primary" to={`/tutor?exercise=${item.id}`}>Work on it with the tutor</Link>
            </ExerciseCard>
          ))}
      </div>
      <div className="study-col">
        <div className="panel pdf-panel">
          <div className="section-label">{pdf?.title || 'Textbook'}</div>
          {pdf ? (
            <PdfViewer documentId={pdf.id} page={pdf.page} onPageChange={(page) => setPdf({ ...pdf, page })} />
          ) : (
            <p className="empty">Pages open here.</p>
          )}
        </div>
      </div>
    </div>
  );
}
