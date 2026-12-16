import { FormEvent, useEffect, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { getGraph, listDocuments } from '../api';
import { studyBooks } from '../books';
import PageHead from '../components/PageHead';
import type { Document } from '../types';
import { useMe, useMeLoaded } from '../me';

const SIGN_IN_ERRORS: Record<string, string> = {
  unauthorized: 'Your Google account is not authorized.',
  oauth_failed: 'Google sign-in failed. Please try again.',
};

export default function HomePage() {
  const [params] = useSearchParams();
  const signInError = SIGN_IN_ERRORS[params.get('error') ?? ''];
  const navigate = useNavigate();
  const me = useMe();
  const loaded = useMeLoaded();
  const [query, setQuery] = useState('');
  const [books, setBooks] = useState<Document[] | null>(null);
  const [concepts, setConcepts] = useState<number | null>(null);

  useEffect(() => {
    listDocuments()
      .then((docs) => setBooks(studyBooks(docs)))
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
    books === null ? 'Checking textbooks' : books.length === 1 ? '1 textbook' : `${books.length} textbooks`;

  return (
    <div className="home">
      <div>
        <PageHead chapter="Preface" title="Learn your textbooks by thinking, not reading answers" />
        {signInError && <p className="error-text" role="alert">{signInError}</p>}
        <p className="home-lede">
          OpenBook maps the concepts in a set of textbooks into a knowledge graph, then tutors you through them
          Socratically: it asks, hints and checks your reasoning instead of handing over the answer, and every
          claim cites the page it came from.
        </p>

        {me && (
          <div className="panel">
            <b>Question.</b> What do you want to learn?
            <form className="ask" onSubmit={submit}>
              <input
                className="line-input"
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder="A topic, or a question about one"
                aria-label="Question"
                autoFocus
              />
              <button type="submit" className="btn btn-primary" disabled={!query.trim()}>
                Start
              </button>
            </form>
          </div>
        )}

        <div className="home-actions">
          <Link to="/graph" className="btn">
            Explore the knowledge graph
          </Link>
          {me && (
            <Link to="/tutor" className="btn">
              Open the tutor
            </Link>
          )}
        </div>

        {books && books.length > 0 && (
          <section className="home-library">
            <h2 className="section-title">In this library</h2>
            <table className="book-table">
              <thead>
                <tr>
                  <th>Book</th>
                  <th className="number">Pages</th>
                </tr>
              </thead>
              <tbody>
                {books.map((book) => (
                  <tr key={book.id}>
                    <td>
                      {book.title}
                      {book.description && <div className="doc-meta">{book.description}</div>}
                    </td>
                    <td className="number">{book.total_pages ?? '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
        )}
      </div>

      <aside className="margin-notes">
        <p>
          {bookLine}
          {concepts ? `, ${concepts} concepts mapped` : ''}.
        </p>
        {loaded && !me && (
          <p>Sign in with Google to use the tutor, quizzes and flashcards. Anyone can sign in as a guest, with a few chats a day.</p>
        )}
        {me && !me.is_admin && <p>Guests can ask {me.chat.daily_limit} questions a day.</p>}
      </aside>
    </div>
  );
}
