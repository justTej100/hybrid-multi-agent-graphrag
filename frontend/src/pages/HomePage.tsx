import { FormEvent, useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { getGraph, listDocuments } from '../api';
import BookManager from '../components/admin/BookManager';
import DatabasePanel from '../components/admin/DatabasePanel';
import type { Document } from '../types';
import { useMe, useMeLoaded } from '../me';

export default function HomePage() {
  const navigate = useNavigate();
  const me = useMe();
  const loaded = useMeLoaded();
  const [query, setQuery] = useState('');
  const [books, setBooks] = useState<Document[] | null>(null);
  const [concepts, setConcepts] = useState<number | null>(null);

  useEffect(() => {
    listDocuments()
      .then((docs) => setBooks(docs.filter((doc) => doc.status === 'ready')))
      .catch(() => setBooks([]));
    getGraph()
      .then((graph) => setConcepts(graph.totals?.entities ?? graph.nodes.length))
      .catch(() => setConcepts(0));
  }, []);

  function submit(event: FormEvent) {
    event.preventDefault();
    const trimmed = query.trim();
    if (!trimmed) return;
    navigate(`/tutor?q=${encodeURIComponent(trimmed)}`);
  }

  const bookLine =
    books === null ? 'Checking textbooks…' : books.length === 1 ? '1 textbook' : `${books.length} textbooks`;
  const conceptLine = concepts ? ` · ${concepts} concepts mapped` : '';

  return (
    <div className="home">
      <h1 className="home-title">Learn your textbooks by thinking, not reading answers</h1>
      <p className="home-lede">
        Argus maps the concepts in a set of textbooks into a knowledge graph, then tutors you through them
        Socratically: it asks, hints and checks your reasoning instead of handing over the answer, and every
        claim cites the page it came from.
      </p>
      <p className="home-ready">
        {bookLine}
        {conceptLine}
      </p>

      {me && (
        <form className="home-search" onSubmit={submit}>
          <input
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="What do you want to learn?"
            aria-label="Question"
            autoFocus
          />
          <button type="submit" className="btn btn-primary" disabled={!query.trim()}>
            Start
          </button>
        </form>
      )}

      <div className="home-actions">
        <Link to="/graph" className="btn btn-primary">
          Explore the knowledge graph
        </Link>
        {me && (
          <Link to="/tutor" className="btn">
            Open the tutor
          </Link>
        )}
        {loaded && !me && (
          <Link to="/login" className="btn">
            Sign in to use the tutor
          </Link>
        )}
      </div>

      {loaded && !me && books && books.length > 0 && (
        <ul className="home-books">
          {books.map((book) => (
            <li key={book.id}>
              <strong>{book.title}</strong>
              {book.description ? <span> — {book.description}</span> : null}
            </li>
          ))}
        </ul>
      )}

      {me && (
        <section className="home-admin" aria-label={me.is_admin ? 'Admin' : 'Books'}>
          <BookManager />
          {me.is_admin && (
            <details className="home-admin-db">
              <summary>Database</summary>
              <DatabasePanel />
            </details>
          )}
        </section>
      )}
    </div>
  );
}
