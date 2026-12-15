import { useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { listDocuments } from '../api';
import { studyBooks } from '../books';
import { useMe } from '../me';
import type { Document } from '../types';

/** The books, numbered like chapters. Signed in, each one opens the tutor on that book. */
export default function Contents() {
  const me = useMe();
  const [params] = useSearchParams();
  const [books, setBooks] = useState<Document[]>([]);

  useEffect(() => {
    listDocuments()
      .then((docs) => setBooks(studyBooks(docs)))
      .catch(() => undefined); // the page itself says what is wrong
  }, []);

  if (books.length === 0) return null;
  return (
    <div className="nav-contents">
      <h2>Contents</h2>
      <ol>
        {books.map((book) => (
          <li key={book.id} className={params.get('document') === book.id ? 'current' : undefined}>
            {me ? <Link to={`/tutor?document=${encodeURIComponent(book.id)}`}>{book.title}</Link> : book.title}
          </li>
        ))}
      </ol>
    </div>
  );
}
