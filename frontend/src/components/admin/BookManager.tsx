import { useCallback, useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  bulkDeleteDocuments,
  continueIngestion,
  deleteDocument,
  getDocumentPages,
  getPdf,
  listDocuments,
  listFlashcardOffers,
  setDocumentPages,
  setDocumentShared,
  setManualFor,
  setFlashcardsOpen,
  subscribeFlashcards,
  unsubscribeFlashcards,
} from '../../api';
import ConfirmDeleteModal from '../ConfirmDeleteModal';
import PagePicker from '../../pagePicker/PagePicker';
import PdfViewer from '../PdfViewer';
import ExerciseReport from './ExerciseReport';
import IngestionStatus from './IngestionStatus';
import ReadAgainModal from './ReadAgainModal';
import UploadPanel from './UploadPanel';
import { booksToActOn, matchingBooks } from './bookSelection';
import { canReadAgain } from './readAgain';
import { useMe } from '../../me';
import type { Document, FlashcardOffer, PageChoice } from '../../types';

function StatusBadge({ status }: { status: string }) {
  const cls =
    status === 'ready' ? 'status-ready' : status === 'error' ? 'status-error' : 'status-processing';
  return <span className={`status ${cls}`}>{status}</span>;
}

/** How often to ask for progress while a book is being processed. */
const POLL_MS = 4000;

/** Pages are waiting and nothing says the work is paused, so the numbers will change soon. */
function inProgress(doc: Document): boolean {
  const state = doc.ingestion;
  if (doc.exercises?.waiting) return true;
  if (doc.status === 'error' || doc.ingest_note) return false;
  return state ? state.embed_left > 0 || state.graph_left > 0 : doc.status === 'processing';
}

type DeleteTarget = { ids: string[]; titles: string[]; label: string };

type Props = {
  /** Show the admin's controls: upload, delete, PDF sharing and flashcard signup. Only takes effect for an admin. */
  manage?: boolean;
};

export default function BookManager({ manage = false }: Props) {
  const me = useMe();
  const isAdmin = Boolean(me?.is_admin);
  const managing = manage && isAdmin;
  const [docs, setDocs] = useState<Document[]>([]);
  const [loading, setLoading] = useState(true);
  const [searchFilter, setSearchFilter] = useState('');
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [error, setError] = useState('');
  const [choosing, setChoosing] = useState<{ doc: Document; file: Blob; choice: PageChoice } | null>(null);
  const [readingAgain, setReadingAgain] = useState<Document | null>(null);
  const [reportId, setReportId] = useState<string | null>(null);
  const [previewDocId, setPreviewDocId] = useState<string | null>(null);
  const [previewPage, setPreviewPage] = useState(1);
  const [deleteTarget, setDeleteTarget] = useState<DeleteTarget | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState('');
  const [offers, setOffers] = useState<FlashcardOffer[]>([]);
  const [busyDoc, setBusyDoc] = useState<string | null>(null);

  const refresh = useCallback(async (quietly = false) => {
    if (!quietly) setLoading(true);
    try {
      const [list, offerList] = await Promise.all([listDocuments(), listFlashcardOffers()]);
      setDocs(list);
      setOffers(offerList);
      setSelected((prev) => {
        const ids = new Set(list.map((d) => d.id));
        return new Set([...prev].filter((id) => ids.has(id)));
      });
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to load');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    refresh();
  }, [refresh]);

  // A new timer after every answer, so slow answers never pile up.
  useEffect(() => {
    if (!managing || !docs.some(inProgress)) return;
    const timer = window.setTimeout(() => {
      if (document.visibilityState === 'visible') listDocuments().then(setDocs).catch(() => setDocs((prev) => [...prev]));
      else setDocs((prev) => [...prev]);
    }, POLL_MS);
    return () => window.clearTimeout(timer);
  }, [managing, docs]);

  const filteredDocs = useMemo(() => matchingBooks(docs, searchFilter), [docs, searchFilter]);
  const chosen = booksToActOn(filteredDocs, selected);

  /** Run one admin action on a book, then show the new state. */
  const act = async (id: string, action: () => Promise<unknown>, problem: string) => {
    setBusyDoc(id);
    setError('');
    try {
      await action();
      await refresh(true);
    } catch (e) {
      setError(e instanceof Error ? e.message : problem);
    } finally {
      setBusyDoc(null);
    }
  };

  const openPages = (doc: Document) =>
    act(
      doc.id,
      async () => {
        const [{ skipped_pages, solution_pages }, file] = await Promise.all([getDocumentPages(doc.id), getPdf(doc.id)]);
        setPreviewDocId(null);
        setReportId(null);
        setChoosing({ doc, file, choice: { skipped: skipped_pages, solutions: solution_pages } });
      },
      'Could not open the pages',
    );

  const savePages = (id: string, choice: PageChoice) =>
    act(
      id,
      async () => {
        await setDocumentPages(id, choice);
        setChoosing(null);
      },
      'Could not change the pages',
    );

  const toggle = (id: string) => {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const openBulkDelete = () => {
    if (!chosen.length) return;
    setDeleteError('');
    setDeleteTarget({
      ids: chosen.map((d) => d.id),
      titles: chosen.map((d) => d.title),
      label: `Delete ${chosen.length} textbook${chosen.length === 1 ? '' : 's'}?`,
    });
  };

  const openSingleDelete = (doc: Document) => {
    setDeleteError('');
    setDeleteTarget({
      ids: [doc.id],
      titles: [doc.title],
      label: `Delete «${doc.title}»?`,
    });
  };

  const confirmDelete = async () => {
    if (!deleteTarget) return;
    setDeleting(true);
    setDeleteError('');
    try {
      if (deleteTarget.ids.length === 1) {
        await deleteDocument(deleteTarget.ids[0]);
      } else {
        await bulkDeleteDocuments(deleteTarget.ids);
      }
      const gone = new Set(deleteTarget.ids);
      setSelected((prev) => new Set([...prev].filter((id) => !gone.has(id))));
      setDeleteTarget(null);
      await refresh();
    } catch (e) {
      setDeleteError(e instanceof Error ? e.message : 'Delete failed');
    } finally {
      setDeleting(false);
    }
  };

  const toggleShared = (doc: Document) =>
    act(doc.id, () => setDocumentShared(doc.id, !doc.shared), 'Failed to update sharing');

  const toggleFlashcardsOpen = (doc: Document) =>
    act(doc.id, () => setFlashcardsOpen(doc.id, !doc.flashcards_open), 'Failed to update signup');

  const toggleSubscribe = (documentId: string, subscribed: boolean) =>
    act(
      documentId,
      () => (subscribed ? unsubscribeFlashcards(documentId) : subscribeFlashcards(documentId)),
      'Subscription update failed',
    );

  // Books that can have a solution manual, and the one whose exercises are shown.
  const books = docs.filter((doc) => !doc.manual_for);
  const reported = managing ? books.find((doc) => doc.id === reportId) : undefined;

  return (
    <div>
      <ConfirmDeleteModal
        open={deleteTarget !== null}
        title={deleteTarget?.label ?? ''}
        items={deleteTarget?.titles ?? []}
        busy={deleting}
        error={deleteError}
        onCancel={() => !deleting && setDeleteTarget(null)}
        onConfirm={confirmDelete}
      />

      {readingAgain && (
        <ReadAgainModal
          doc={readingAgain}
          onClose={() => {
            setReadingAgain(null);
            void refresh(true);
          }}
        />
      )}

      {/* On the Tutor page the tab already says Books, so only the Admin page gets a heading. */}
      {managing && <h2 className="section-title">Manage books</h2>}
      <p className="page-sub">
        {managing
          ? 'Upload a PDF, choose its pages, and OpenBook makes it searchable and adds its concepts to the graph. Deleting a book removes its pages, vectors and graph entries.'
          : 'Study a book with the tutor, preview the PDFs you can open, or sign up for flashcards by email.'}
      </p>

      {managing && <UploadPanel books={books} onUploaded={() => refresh(true)} />}

      {choosing && (
        <div className="panel book-pages">
          <p className="section-label">{choosing.doc.title}</p>
          <PagePicker
            key={choosing.doc.id}
            file={choosing.file}
            initial={choosing.choice}
            manual={Boolean(choosing.doc.manual_for)}
            busy={busyDoc === choosing.doc.id}
            confirmLabel={() => 'Save pages'}
            onConfirm={(_count, choice) => savePages(choosing.doc.id, choice)}
            onCancel={() => setChoosing(null)}
          />
        </div>
      )}

      {reported && (
        <ExerciseReport
          key={reported.id}
          doc={reported}
          books={books.filter((doc) => doc.id !== reported.id)}
          onChanged={() => refresh(true)}
          onClose={() => setReportId(null)}
        />
      )}

      {previewDocId && (
        <div className="panel book-pages">
          <PdfViewer documentId={previewDocId} page={previewPage} onPageChange={setPreviewPage} />
        </div>
      )}

      {error && <p className="login-error" role="alert">{error}</p>}

      <div style={{ marginTop: managing ? '1.5rem' : 0 }}>
        <p className="section-label">Books</p>
        <div className="toolbar">
          <input
            placeholder="Search by title or description"
            aria-label="Search books"
            value={searchFilter}
            onChange={(e) => setSearchFilter(e.target.value)}
            style={{ padding: '0.4rem 0.6rem', background: 'var(--bg)', border: '1px solid var(--border)', borderRadius: 6 }}
          />
          <button type="button" className="btn btn-ghost" onClick={() => refresh()}>
            Refresh
          </button>
          {managing && (
            <>
              <button type="button" className="btn btn-ghost" onClick={() => setSelected(new Set(filteredDocs.map((d) => d.id)))}>
                Select all
              </button>
              <button type="button" className="btn btn-ghost" onClick={() => setSelected(new Set())}>
                Clear
              </button>
              <button type="button" className="btn btn-danger" disabled={!chosen.length || deleting} onClick={openBulkDelete}>
                Delete ({chosen.length})
              </button>
            </>
          )}
        </div>

        {loading && <p className="loading">Loading…</p>}
        {!loading && filteredDocs.length === 0 && <p className="empty">No textbooks yet.</p>}
        {filteredDocs.map((doc) => (
          <div key={doc.id} className="doc-row">
            <div style={{ display: 'flex', gap: '0.75rem', alignItems: 'flex-start' }}>
              {managing && (
                <input
                  type="checkbox"
                  aria-label={`Select ${doc.title}`}
                  checked={selected.has(doc.id)}
                  onChange={() => toggle(doc.id)}
                />
              )}
              <div>
                <div className="doc-row-title">{doc.title}</div>
                <div className="doc-meta">
                  {doc.description ? `${doc.description} · ` : ''}
                  <StatusBadge status={doc.status} />
                  {doc.shared ? ' · PDF shared' : ' · PDF private'}
                  {doc.flashcards_open ? ' · Flashcard signup open' : ''}
                  {doc.ingestion?.skipped ? ` · ${doc.ingestion.skipped} pages skipped` : ''}
                  {doc.ingestion?.solutions ? ` · ${doc.ingestion.solutions} pages of solutions` : ''}
                  {doc.exercises?.found ? ` · ${doc.exercises.matched} of ${doc.exercises.found} exercises with a solution` : ''}
                  {doc.manual_for
                    ? ` · Solution manual of ${docs.find((book) => book.id === doc.manual_for)?.title ?? 'a deleted book'}`
                    : ''}
                </div>
                {managing && (
                  <IngestionStatus
                    doc={doc}
                    busy={busyDoc === doc.id}
                    onContinue={(action) => act(doc.id, () => continueIngestion(doc.id, action), 'Could not continue')}
                  />
                )}
              </div>
            </div>
            <div style={{ display: 'flex', gap: '0.35rem', flexWrap: 'wrap' }}>
              {doc.status === 'ready' && !doc.manual_for && (
                <Link to={`/tutor?document=${doc.id}`} className="btn btn-ghost">
                  Study
                </Link>
              )}
              {(isAdmin || doc.shared) && (
              <button type="button" className="btn btn-ghost" onClick={() => {
                setChoosing(null);
                setPreviewDocId(doc.id);
                setPreviewPage(1);
              }}>
                Preview
              </button>
              )}
              {managing && (
                <button
                  type="button"
                  className="btn btn-ghost"
                  disabled={busyDoc === doc.id}
                  onClick={() => toggleShared(doc)}
                >
                  {doc.shared ? 'Stop sharing PDF' : 'Share PDF'}
                </button>
              )}
              {managing && doc.ingestion && (
                <button type="button" className="btn btn-ghost" disabled={busyDoc === doc.id} onClick={() => openPages(doc)}>
                  Choose pages
                </button>
              )}
              {managing && canReadAgain(doc) && (
                <button type="button" className="btn btn-ghost" disabled={busyDoc === doc.id} onClick={() => setReadingAgain(doc)}>
                  Read again
                </button>
              )}
              {managing && doc.ingestion && !doc.manual_for && (
                <button
                  type="button"
                  className="btn btn-ghost"
                  onClick={() => {
                    setChoosing(null);
                    setReportId(reportId === doc.id ? null : doc.id);
                  }}
                >
                  Exercises
                </button>
              )}
              {managing && doc.manual_for && (
                <button
                  type="button"
                  className="btn btn-ghost"
                  disabled={busyDoc === doc.id}
                  onClick={() => act(doc.id, () => setManualFor(doc.id, null), 'Could not change the manual')}
                >
                  Make it a book to study
                </button>
              )}
              {managing && doc.status === 'ready' && !doc.manual_for && (
                <button
                  type="button"
                  className="btn btn-ghost"
                  disabled={busyDoc === doc.id}
                  onClick={() => toggleFlashcardsOpen(doc)}
                >
                  {doc.flashcards_open ? 'Close flashcard signup' : 'Open flashcard signup'}
                </button>
              )}
              {managing && (
                <button type="button" className="btn btn-danger" disabled={deleting} onClick={() => openSingleDelete(doc)}>
                  Delete
                </button>
              )}
            </div>
          </div>
        ))}
      </div>

      {offers.length > 0 && (
        <div style={{ marginTop: '1.5rem' }}>
          <p className="section-label">Flashcard signup</p>
          <p className="page-sub" style={{ marginBottom: '0.75rem' }}>
            {managing
              ? 'Guests can subscribe to these textbooks. Generate flashcards in the Tutor (Flashcards tab) and send them to subscribers.'
              : 'Subscribe to get flashcards by email when the admin sends a deck for that textbook. Unsubscribe anytime.'}
          </p>
          {offers.map((offer) => (
            <div key={offer.document_id} className="doc-row">
              <div>
                <div className="doc-row-title">{offer.title}</div>
                <div className="doc-meta">
                  {offer.description ? `${offer.description} · ` : ''}
                  {offer.subscriber_count} subscriber{offer.subscriber_count === 1 ? '' : 's'}
                  {offer.subscribed ? ' · You are subscribed' : ''}
                </div>
              </div>
              <button
                type="button"
                className={offer.subscribed ? 'btn btn-ghost' : 'btn btn-primary'}
                disabled={busyDoc === offer.document_id}
                onClick={() => toggleSubscribe(offer.document_id, offer.subscribed)}
              >
                {offer.subscribed ? 'Unsubscribe' : 'Subscribe'}
              </button>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
