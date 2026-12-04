import { useRef, useState } from 'react';
import { MAX_PDF_MB, uploadBook } from '../../api';
import PagePicker from '../../pagePicker/PagePicker';

type Props = { onUploaded: () => void };

/** Upload a book: pick the PDF, choose its pages, confirm. Nothing leaves the browser before the last step. */
export default function UploadPanel({ onUploaded }: Props) {
  const fileRef = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState('');
  const [description, setDescription] = useState('');
  const [shared, setShared] = useState(false);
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

  const upload = async (pageCount: number, skippedPages: number[]) => {
    if (!file) return;
    setBusy(true);
    setError('');
    setSent(0);
    try {
      const { worker } = await uploadBook(
        file,
        { title: title.trim() || file.name.replace(/\.pdf$/i, ''), description: description.trim(), shared, pageCount, skippedPages },
        setSent,
      );
      setMessage(
        worker === 'running'
          ? 'Uploaded. Its progress is in the list below, and you can close this page.'
          : 'Uploaded and queued. Work starts within the hour, and you can close this page.',
      );
      clear();
      setTitle('');
      setDescription('');
      setShared(false);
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
      {!file && !message && !error && (
        <p className="doc-meta upload-msg">Up to {MAX_PDF_MB} MB. You choose the pages next, before anything is uploaded.</p>
      )}
      {message && <p className="doc-meta upload-msg" role="status">{message}</p>}
      {error && <p className="login-error upload-msg" role="alert">{error}</p>}
      {sent !== null && <p className="doc-meta upload-msg" role="status">Uploading… {Math.round(sent * 100)}%</p>}
      {file && (
        <PagePicker
          key={`${file.name}-${file.size}-${file.lastModified}`}
          file={file}
          busy={busy}
          confirmLabel={(kept) => `Upload and process ${kept} page${kept === 1 ? '' : 's'}`}
          onConfirm={upload}
          onCancel={clear}
        />
      )}
    </div>
  );
}
