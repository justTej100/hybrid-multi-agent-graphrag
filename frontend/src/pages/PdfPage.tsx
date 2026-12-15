import { useState } from 'react';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import PageHead from '../components/PageHead';
import PdfViewer from '../components/PdfViewer';

/** One book open at one page: /pdf/<id>?page=N. Links in flashcard emails lead here. */
export default function PdfPage() {
  const { documentId = '' } = useParams();
  const [params] = useSearchParams();
  const [page, setPage] = useState(Math.max(1, Number.parseInt(params.get('page') ?? '', 10) || 1));

  return (
    <div>
      <PageHead chapter="From the library" title="Textbook" />
      <p className="page-sub">
        <Link to={`/tutor?document=${encodeURIComponent(documentId)}`}>Study this book with the tutor</Link>
      </p>
      <PdfViewer documentId={documentId} page={page} onPageChange={setPage} />
    </div>
  );
}
