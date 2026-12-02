import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  bulkDeleteDocuments,
  deleteDocument,
  getDocumentStatus,
  listDocuments,
  listFlashcardOffers,
  setDocumentShared,
  setFlashcardsOpen,
  subscribeFlashcards,
  unsubscribeFlashcards,
  uploadDocument,
} from '../../api';
import ConfirmDeleteModal from '../ConfirmDeleteModal';
import PdfViewer from '../PdfViewer';
import { useMe } from '../../me';
import type { Document, FlashcardOffer } from '../../types';

function StatusBadge({ status }: { status: string }) {
  const cls =
    status === 'ready' ? 'status-ready' : status === 'error' ? 'status-error' : 'status-processing';
  return <span className={`status ${cls}`}>{status}</span>;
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
  const [uploading, setUploading] = useState(false);
  const [uploadMsg, setUploadMsg] = useState('');
  const fileRef = useRef<HTMLInputElement>(null);
  const [title, setTitle] = useState('');
  const [description, setDescription] = useState('');
  const [shareOnUpload, setShareOnUpload] = useState(false);
  const [previewFile, setPreviewFile] = useState<File | null>(null);
  const [previewBlobUrl, setPreviewBlobUrl] = useState<string | null>(null);
  const [previewDocId, setPreviewDocId] = useState<string | null>(null);
  const [previewPage, setPreviewPage] = useState(1);
  const [deleteTarget, setDeleteTarget] = useState<DeleteTarget | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState('');
  const [offers, setOffers] = useState<FlashcardOffer[]>([]);
  const [subBusy, setSubBusy] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    setLoading(true);
    try {
      const [list, offerList] = await Promise.all([listDocuments(), listFlashcardOffers()]);
      setDocs(list);
      setOffers(offerList);
      setSelected((prev) => {
        const ids = new Set(list.map((d) => d.id));
        return new Set([...prev].filter((id) => ids.has(id)));
      });
    } catch (e) {
      setUploadMsg(e instanceof Error ? e.message : 'Failed to load');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    refresh();
  }, [refresh]);

  useEffect(() => {
    return () => {
      if (previewBlobUrl) URL.revokeObjectURL(previewBlobUrl);
    };
  }, [previewBlobUrl]);

  const filteredDocs = useMemo(() => {
    const q = searchFilter.trim().toLowerCase();
    if (!q) return docs;
    return docs.filter(
      (d) =>
        d.title.toLowerCase().includes(q) ||
        (d.description || '').toLowerCase().includes(q),
    );
  }, [docs, searchFilter]);

  const pollUntilReady = async (id: string) => {
    for (let i = 0; i < 120; i++) {
      const st = await getDocumentStatus(id);
      if (st.status === 'ready' || st.status === 'error') {
        return st;
      }
      await new Promise((r) => setTimeout(r, 2000));
    }
    return null;
  };

  const handleFileChange = () => {
    const file = fileRef.current?.files?.[0] ?? null;
    if (previewBlobUrl) URL.revokeObjectURL(previewBlobUrl);
    if (file) {
      setPreviewFile(file);
      setPreviewBlobUrl(URL.createObjectURL(file));
      setPreviewDocId(null);
      setPreviewPage(1);
    } else {
      setPreviewFile(null);
      setPreviewBlobUrl(null);
    }
  };

  const handleUpload = async () => {
    const file = fileRef.current?.files?.[0];
    if (!file) {
      setUploadMsg('Choose a PDF first.');
      return;
    }
    setUploading(true);
    setUploadMsg('Uploading…');
    try {
      const docTitle = title.trim() || file.name;
      const { id } = await uploadDocument(file, docTitle, description.trim() || undefined, shareOnUpload);
      setPreviewDocId(id);
      setPreviewFile(null);
      if (previewBlobUrl) {
        URL.revokeObjectURL(previewBlobUrl);
        setPreviewBlobUrl(null);
      }
      setPreviewPage(1);
      setUploadMsg('Processing PDF…');
      const result = await pollUntilReady(id);
      if (result?.status === 'ready') {
        setUploadMsg('Ready to study.');
        setTitle('');
        setDescription('');
        setShareOnUpload(false);
        if (fileRef.current) fileRef.current.value = '';
      } else {
        setUploadMsg(result?.error_message || 'Processing failed.');
      }
      await refresh();
    } catch (e) {
      setUploadMsg(e instanceof Error ? e.message : 'Upload failed');
    } finally {
      setUploading(false);
    }
  };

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

  const toggleShared = async (doc: Document) => {
    setSubBusy(doc.id);
    try {
      await setDocumentShared(doc.id, !doc.shared);
      await refresh();
    } catch (e) {
      setUploadMsg(e instanceof Error ? e.message : 'Failed to update sharing');
    } finally {
      setSubBusy(null);
    }
  };

  const toggleFlashcardsOpen = async (doc: Document) => {
    setSubBusy(doc.id);
    try {
      await setFlashcardsOpen(doc.id, !doc.flashcards_open);
      await refresh();
    } catch (e) {
      setUploadMsg(e instanceof Error ? e.message : 'Failed to update signup');
    } finally {
      setSubBusy(null);
    }
  };

  const toggleSubscribe = async (documentId: string, subscribed: boolean) => {
    setSubBusy(documentId);
    try {
      if (subscribed) await unsubscribeFlashcards(documentId);
      else await subscribeFlashcards(documentId);
      await refresh();
    } catch (e) {
      setUploadMsg(e instanceof Error ? e.message : 'Subscription update failed');
    } finally {
      setSubBusy(null);
    }
  };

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
          ? 'Upload a PDF to embed it and add its concepts to the graph. Deleting a book removes its pages, vectors and graph entries.'
          : 'Study a book with the tutor, preview the PDFs you can open, or sign up for flashcards by email.'}
      </p>

      {managing && (
      <div className="upload-compact panel">
        <p className="section-label">Upload</p>
        <div className="upload-row">
          <input
            id="title"
            className="upload-input"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="Title (defaults to filename)"
          />
          <label className="btn btn-ghost upload-file-btn">
            {previewFile ? previewFile.name : 'Choose PDF'}
            <input
              id="pdf"
              ref={fileRef}
              type="file"
              accept=".pdf,application/pdf"
              hidden
              onChange={handleFileChange}
            />
          </label>
          <button type="button" className="btn btn-primary" disabled={uploading} onClick={handleUpload}>
            {uploading ? 'Working…' : 'Upload'}
          </button>
        </div>
        <textarea
          id="description"
          className="upload-description"
          value={description}
          onChange={(e) => setDescription(e.target.value)}
          placeholder="Description (optional)"
          rows={2}
        />
        <label className="doc-meta" style={{ display: 'flex', gap: '0.4rem', alignItems: 'center' }}>
          <input type="checkbox" checked={shareOnUpload} onChange={(e) => setShareOnUpload(e.target.checked)} />
          Let guests open this PDF (only tick this if you may share the book)
        </label>
        {uploadMsg && <p className={uploadMsg.includes('Ready') ? 'doc-meta upload-msg' : 'login-error upload-msg'}>{uploadMsg}</p>}
        <div className="upload-preview">
          <PdfViewer
            file={previewBlobUrl ?? previewFile ?? undefined}
            documentId={previewBlobUrl || previewFile ? null : previewDocId}
            page={previewPage}
            onPageChange={setPreviewPage}
          />
        </div>
      </div>
      )}

      {!managing && previewDocId && (
        <div className="panel" style={{ marginBottom: '1rem' }}>
          <PdfViewer documentId={previewDocId} page={previewPage} onPageChange={setPreviewPage} />
        </div>
      )}

      <div style={{ marginTop: managing ? '1.5rem' : 0 }}>
        <p className="section-label">Books</p>
        <div className="toolbar">
          <input
            placeholder="Search by title or description"
            value={searchFilter}
            onChange={(e) => setSearchFilter(e.target.value)}
            style={{ padding: '0.4rem 0.6rem', background: 'var(--bg)', border: '1px solid var(--border)', borderRadius: 6 }}
          />
          <button type="button" className="btn btn-ghost" onClick={refresh}>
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
                </div>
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
                setPreviewDocId(doc.id);
                setPreviewFile(null);
                if (previewBlobUrl) {
                  URL.revokeObjectURL(previewBlobUrl);
                  setPreviewBlobUrl(null);
                }
                setPreviewPage(1);
              }}>
                Preview
              </button>
              )}
              {managing && (
                <button
                  type="button"
                  className="btn btn-ghost"
                  disabled={subBusy === doc.id}
                  onClick={() => toggleShared(doc)}
                >
                  {doc.shared ? 'Stop sharing PDF' : 'Share PDF'}
                </button>
              )}
              {managing && doc.status === 'ready' && (
                <button
                  type="button"
                  className="btn btn-ghost"
                  disabled={subBusy === doc.id}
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
                disabled={subBusy === offer.document_id}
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
