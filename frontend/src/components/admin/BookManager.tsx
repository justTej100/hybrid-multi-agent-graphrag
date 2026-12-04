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
  setFlashcardsOpen,
  subscribeFlashcards,
  unsubscribeFlashcards,
} from '../../api';
import ConfirmDeleteModal from '../ConfirmDeleteModal';
import PagePicker from '../../pagePicker/PagePicker';
import PdfViewer from '../PdfViewer';
import IngestionStatus from './IngestionStatus';
import UploadPanel from './UploadPanel';
import { useMe } from '../../me';
import type { Document, FlashcardOffer } from '../../types';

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
  const [choosing, setChoosing] = useState<{ doc: Document; file: Blob; skipped: number[] } | null>(null);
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

  const filteredDocs = useMemo(() => {
    const q = searchFilter.trim().toLowerCase();
    if (!q) return docs;
    return docs.filter(
      (d) =>
        d.title.toLowerCase().includes(q) ||
        (d.description || '').toLowerCase().includes(q),
    );
  }, [docs, searchFilter]);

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
        const [{ skipped_pages }, file] = await Promise.all([getDocumentPages(doc.id), getPdf(doc.id)]);
        setPreviewDocId(null);
        setChoosing({ doc, file, skipped: skipped_pages });
      },
      'Could not open the pages',
    );

  const savePages = (id: string, skipped: number[]) =>
    act(
      id,
      async () => {
        await setDocumentPages(id, skipped);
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
    if (!selected.size) return;
    const titles = docs.filter((d) => selected.has(d.id)).map((d) => d.title);
    setDeleteError('');
    setDeleteTarget({
      ids: [...selected],
      titles,
      label: `Delete ${titles.length} textbook(s)?`,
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
      setSelected(new Set());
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

      {/* On the Tutor page the tab already says Books, so only the Admin page gets a heading. */}
      {managing && <h2 className="section-title">Manage books</h2>}
      <p className="page-sub">
        {managing
          ? 'Upload a PDF, choose its pages, and Argus makes it searchable and adds its concepts to the graph. Deleting a book removes its pages, vectors and graph entries.'
          : 'Study a book with the tutor, preview the PDFs you can open, or sign up for flashcards by email.'}
      </p>

      {managing && <UploadPanel onUploaded={() => refresh(true)} />}

      {choosing && (
        <div className="panel book-pages">
          <p className="section-label">{choosing.doc.title}</p>
          <PagePicker
            key={choosing.doc.id}
            file={choosing.file}
            initialSkipped={choosing.skipped}
            busy={busyDoc === choosing.doc.id}
            confirmLabel={() => 'Save pages'}
            onConfirm={(_count, skipped) => savePages(choosing.doc.id, skipped)}
            onCancel={() => setChoosing(null)}
          />
        </div>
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
            value={searchFilter}
            onChange={(e) => setSearchFilter(e.target.value)}
            style={{ padding: '0.4rem 0.6rem', background: 'var(--bg)', border: '1px solid var(--border)', borderRadius: 6 }}
          />
          <button type="button" className="btn btn-ghost" onClick={() => refresh()}>
            Refresh
          </button>
          {managing && (
            <>
              <button type="button" className="btn btn-ghost" onClick={() => setSelected(new Set(docs.map((d) => d.id)))}>
                Select all
              </button>
              <button type="button" className="btn btn-ghost" onClick={() => setSelected(new Set())}>
                Clear
              </button>
              <button type="button" className="btn btn-danger" disabled={!selected.size || deleting} onClick={openBulkDelete}>
                Delete ({selected.size})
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
                <input type="checkbox" checked={selected.has(doc.id)} onChange={() => toggle(doc.id)} />
              )}
              <div>
                <div className="doc-row-title">{doc.title}</div>
                <div className="doc-meta">
                  {doc.description ? `${doc.description} · ` : ''}
                  <StatusBadge status={doc.status} />
                  {doc.shared ? ' · PDF shared' : ' · PDF private'}
                  {doc.flashcards_open ? ' · Flashcard signup open' : ''}
                  {doc.ingestion?.skipped ? ` · ${doc.ingestion.skipped} pages skipped` : ''}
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
              {doc.status === 'ready' && (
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
              {managing && doc.status === 'ready' && (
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
