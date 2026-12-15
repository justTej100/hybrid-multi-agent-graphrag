import { useRef, useState } from 'react';
import { MAX_PDF_MB, uploadBook } from '../../api';
import PagePicker from '../../pagePicker/PagePicker';
import type { Document, PageChoice } from '../../types';

type Props = {
  /** Books a solution manual can belong to. */
  books: Document[];
  onUploaded: () => void;
};

/** Upload a book: pick the PDF, choose its pages, confirm. Nothing leaves the browser before the last step. */
export default function UploadPanel({ books, onUploaded }: Props) {
  const fileRef = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState('');
  const [description, setDescription] = useState('');
  const [shared, setShared] = useState(false);
  const [manualFor, setManualFor] = useState('');
  const [sent, setSent] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');

  const clear = () => {
    setFile(null);
    if (fileRef.current) fileRef.current.value = '';
  };

  const pick = (chosen: File | null) => {
    setMessage('');
    setError('');
    if (chosen && !chosen.name.toLowerCase().endsWith('.pdf')) {
      setError('Only PDF files can be uploaded.');
      return clear();
    }
    if (chosen && chosen.size > MAX_PDF_MB * 1024 * 1024) {
      setError(
        `This PDF is ${Math.ceil(chosen.size / 1024 / 1024)} MB. Storage accepts files up to ${MAX_PDF_MB} MB, so compress or split it first.`,
      );
      return clear();
    }
    setFile(chosen);
  };

  const upload = async (pageCount: number, choice: PageChoice) => {
    if (!file) return;
    setBusy(true);
    setError('');
    setSent(0);
    try {
      const { worker } = await uploadBook(
        file,
        {
          title: title.trim() || file.name.replace(/\.pdf$/i, ''),
          description: description.trim(),
          shared,
          manualFor: manualFor || null,
          pageCount,
          choice,
        },
        setSent,
      );
      setMessage(
        worker === 'running'
          ? 'Uploaded. Its progress is in the list below, and you can close this page.'
          : 'Uploaded and queued. Work starts at 5am or 5pm MST, and you can close this page.',
      );
      clear();
      setTitle('');
      setDescription('');
      setShared(false);
      setManualFor('');
      onUploaded();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Upload failed');
    } finally {
      setBusy(false);
      setSent(null);
    }
  };

  return (
    <div className="upload-compact panel">
      <p className="section-label">Upload</p>
      <div className="upload-row">
        <input
          id="title"
          className="upload-input"
          aria-label="Title"
          value={title}
          maxLength={300}
          onChange={(e) => setTitle(e.target.value)}
          placeholder="Title (defaults to filename)"
        />
        <label className="btn btn-ghost upload-file-btn">
          {file ? file.name : 'Choose PDF'}
          <input
            id="pdf"
            ref={fileRef}
            type="file"
            accept=".pdf,application/pdf"
            className="visually-hidden"
            disabled={busy}
            onChange={(e) => pick(e.target.files?.[0] ?? null)}
          />
        </label>
      </div>
      <textarea
        id="description"
        className="upload-description"
        aria-label="Description"
        value={description}
        maxLength={2000}
        onChange={(e) => setDescription(e.target.value)}
        placeholder="Description (optional)"
        rows={2}
      />
      <label className="doc-meta upload-share">
        <input type="checkbox" checked={shared} onChange={(e) => setShared(e.target.checked)} />
        Let guests open this PDF (only tick this if you may share the book)
      </label>
      {books.length > 0 && (
        <label className="doc-meta match-manual">
          This PDF is{' '}
          <select value={manualFor} disabled={busy} onChange={(e) => setManualFor(e.target.value)}>
            <option value="">a book to study</option>
            {books.map((book) => <option key={book.id} value={book.id}>the solution manual of {book.title}</option>)}
          </select>
        </label>
      )}
      {!file && !message && !error && (
        <p className="doc-meta upload-msg">Up to {MAX_PDF_MB} MB. You choose the pages next, before anything is uploaded.</p>
      )}
      {message && <p className="doc-meta upload-msg" role="status">{message}</p>}
      {error && <p className="login-error upload-msg" role="alert">{error}</p>}
      {sent !== null && <p className="doc-meta upload-msg" role="status">Uploading… {Math.round(sent * 100)}%</p>}
      {file && (
        <PagePicker
          key={`${file.name}-${file.size}-${file.lastModified}-${Boolean(manualFor)}`}
          file={file}
          manual={Boolean(manualFor)}
          busy={busy}
          confirmLabel={(kept) => `Upload and ${manualFor ? 'read' : 'process'} ${kept} page${kept === 1 ? '' : 's'}`}
          onConfirm={upload}
          onCancel={clear}
        />
      )}
    </div>
  );
}
