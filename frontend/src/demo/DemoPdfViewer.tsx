import { useEffect, useState } from 'react';
import { pdfUrl } from '../api';
import { BOOKS, bookTitle, pageText } from './sampleData';

type Props = {
  documentId?: string | null;
  file?: string | File | null;
  page: number;
  onPageChange?: (page: number) => void;
};

/**
 * Stands in for PdfViewer in the demo: the sample books are not real PDFs, so
 * it draws a plain page with the book's title, the page number and sample text.
 * Like the real one it asks the backend first, which refuses a guest a book that is not shared.
 */
export default function DemoPdfViewer({ documentId, file, page, onPageChange }: Props) {
  const [current, setCurrent] = useState(page);
  const [refused, setRefused] = useState('');
  useEffect(() => setCurrent(page), [page, documentId]);
  useEffect(() => {
    setRefused('');
    if (file || !documentId) return;
    let cancelled = false;
    void fetch(pdfUrl(documentId)).then(async (res) => {
      const detail = res.ok ? '' : (await res.json()).detail;
      if (!cancelled) setRefused(detail);
    });
    return () => {
      cancelled = true;
    };
  }, [documentId, file]);

  if (!file && !documentId) return <p className="empty">Choose a PDF to preview.</p>;
  if (refused) return <p className="empty">{refused}</p>;

  const total = BOOKS.find((book) => book.id === documentId)?.total_pages ?? 24;
  const title = file ? (typeof file === 'string' ? file : file.name) : bookTitle(documentId!);
  const text = documentId ? pageText(documentId, current) : 'Your uploaded PDF would appear here.';

  function go(next: number) {
    const clamped = Math.max(1, Math.min(total, next));
    setCurrent(clamped);
    onPageChange?.(clamped);
  }

  return (
    <div className="pdf-panel">
      <div className="pdf-toolbar">
        <span>
          Page <input type="number" min={1} max={total} value={current} onChange={(e) => go(Number(e.target.value) || 1)} /> / {total}
        </span>
      </div>
      <div className="pdf-viewport">
        <div className="demo-page">
          <div className="demo-page-head">
            <span>{title}</span>
            <span>{current}</span>
          </div>
          <p className="demo-page-text">{text}</p>
          {Array.from({ length: 9 }, (_, i) => (
            <div key={i} className="demo-page-line" style={{ width: `${92 - ((i * 17) % 30)}%` }} />
          ))}
          <p className="demo-page-note">Sample page. The real app shows the PDF page here.</p>
        </div>
      </div>
    </div>
  );
}
