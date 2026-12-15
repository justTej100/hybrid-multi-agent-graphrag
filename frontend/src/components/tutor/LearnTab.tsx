import { FormEvent, useEffect, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { chat, getSession, listDocuments, listExercises, listSessions } from '../../api';
import { studyBooks } from '../../books';
import AnswerBlock from '../AnswerBlock';
import PdfViewer from '../PdfViewer';
import { useMe } from '../../me';
import ExerciseCard from './ExerciseCard';
import { sessionToResume } from './resumeSession';
import MathText from '../../rich/MathText';
import type { ChatMessage, Document, Exercise, Provider, RetrievalMode, Scope, Source } from '../../types';

type Turn = ChatMessage & { sources?: Source[]; citationErrors?: string[] };

export default function LearnTab() {
  const me = useMe();
  const [searchParams] = useSearchParams();
  const initialDoc = searchParams.get('document');
  const incoming = searchParams.get('q');
  const exerciseId = searchParams.get('exercise');
  const [exercise, setExercise] = useState<Exercise | null>(null);
  const [docs, setDocs] = useState<Document[]>([]);
  const [scopeType, setScopeType] = useState<'library' | 'document'>(initialDoc ? 'document' : 'library');
  const [documentId, setDocumentId] = useState(initialDoc ?? '');
  const [retrievalMode, setRetrievalMode] = useState<RetrievalMode>('auto');
  const [provider, setProvider] = useState<Provider>('default');
  const [tutor, setTutor] = useState(true);
  const [messages, setMessages] = useState<Turn[]>([]);
  const [prompt, setPrompt] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [pdfDocId, setPdfDocId] = useState<string | null>(null);
  const [pdfPage, setPdfPage] = useState(1);
  const [pdfTitle, setPdfTitle] = useState('');
  const sessionId = useRef<string | null>(null);
  const started = useRef<string | null>(null);
  const lastQuestion = useRef<HTMLDivElement>(null);
  const asked = useRef(false);

  useEffect(() => {
    listDocuments()
      .then((list) => {
        setDocs(studyBooks(list));
        if (initialDoc) setDocumentId(initialDoc);
      })
      .catch(() => setDocs([]));
  }, [initialDoc]);

  useEffect(() => {
    if (!exerciseId) return;
    listExercises()
      .then((list) => {
        const found = list.find((item) => item.id === exerciseId);
        if (found) setExercise(found);
        else setError('This exercise is not available any more.');
      })
      .catch((err) => setError(err instanceof Error ? err.message : 'The exercise could not be loaded'));
  }, [exerciseId]);

  // Keep the newest question in view, and its answer under it. An old thread opens at its start.
  useEffect(() => {
    if (asked.current) lastQuestion.current?.scrollIntoView?.({ block: 'start' });
  }, [messages]);

  function scope(): Scope {
    if (scopeType === 'document' && documentId) return { type: 'document', document_id: documentId };
    return { type: 'library' };
  }

  function openPdf(source: Source | undefined, page?: number) {
    if (!source) return;
    setPdfDocId(source.document_id);
    setPdfPage(page ?? source.page_number);
    setPdfTitle(source.document_title || 'Source');
  }

  async function ask(question: string, continueSession: boolean, prior?: Turn[]) {
    const trimmed = question.trim();
    if (!trimmed || busy || (exerciseId && !exercise)) return;
    const history: Turn[] = [...(prior ?? messages), { role: 'user', content: trimmed }];
    asked.current = true;
    setMessages(history);
    setPrompt('');
    setBusy(true);
    setError('');
    try {
      const response = await chat(
        history.map(({ role, content }) => ({ role, content })),
        tutor || exerciseId ? 'tutor' : 'chat',
        scope(),
        false,
        continueSession ? sessionId.current : null,
        retrievalMode,
        provider,
        exerciseId ?? undefined,
      );
      const saved = response.meta.session_id;
      if (typeof saved === 'string') sessionId.current = saved;
      const sources = response.sources ?? [];
      const citationErrors = response.eval?.citation_errors;
      setMessages([...history, { role: 'assistant', content: response.brief, sources, citationErrors }]);
      openPdf(sources[0]);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Chat failed');
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => {
    if (incoming) {
      if (started.current === `q:${incoming}`) return;
      started.current = `q:${incoming}`;
      sessionId.current = null;
      setMessages([]);
      void ask(incoming, false, []);
      return;
    }
    if (!me?.is_admin || started.current || exerciseId) return;
    started.current = 'resume';
    listSessions()
      .then((sessions) => {
        const latest = sessionToResume(sessions, initialDoc);
        return latest ? getSession(latest.id) : null;
      })
      .then((session) => {
        if (!session) return;
        sessionId.current = session.id;
        const turns: Turn[] = session.messages.map((message) => ({
          role: message.role,
          content: message.content,
          sources: message.sources ?? undefined,
        }));
        setMessages(turns);
        const last = [...turns].reverse().find((turn) => turn.role === 'assistant' && turn.sources?.length);
        openPdf(last?.sources?.[0]);
      })
      .catch(() => undefined);
    // ask closes over the empty initial message list, which is what a fresh search needs.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [incoming, me]);

  function submit(event: FormEvent) {
    event.preventDefault();
    void ask(prompt, true);
  }

  return (
    <div className="study-grid">
      <div>
        <div className="scope-row">
          {exerciseId ? (
            <Link className="btn" to="/tutor?tab=practice">All exercises</Link>
          ) : (
          <>
          <select value={scopeType} onChange={(event) => setScopeType(event.target.value as 'library' | 'document')} aria-label="Where to search">
            <option value="library">Whole library</option>
            <option value="document">One textbook</option>
          </select>
          {scopeType === 'document' && (
            <select value={documentId} onChange={(event) => setDocumentId(event.target.value)} aria-label="Textbook">
              <option value="">Select…</option>
              {docs.map((doc) => (
                <option key={doc.id} value={doc.id}>
                  {doc.title}
                </option>
              ))}
            </select>
          )}
          <label className="tutor-toggle" title="The tutor asks questions and gives hints instead of explaining">
            <input type="checkbox" checked={tutor} onChange={(event) => setTutor(event.target.checked)} /> Socratic tutor
          </label>
          </>
          )}
          <select
            value={retrievalMode}
            onChange={(event) => setRetrievalMode(event.target.value as RetrievalMode)}
            title="How the tutor looks things up"
            aria-label="Retrieval mode"
          >
            <option value="auto">Search: tutor decides</option>
            <option value="vector">Search: text similarity</option>
            <option value="graph">Search: concept graph</option>
            <option value="hybrid">Search: both combined</option>
          </select>
          {(me?.llm?.providers.length ?? 0) > 1 && (
            <select
              value={provider}
              onChange={(event) => setProvider(event.target.value as Provider)}
              aria-label="Answer model"
              title="Which model writes the answer"
            >
              <option value="default">Model: default ({me?.llm?.default})</option>
              {me?.llm?.providers.map((name) => (
                <option key={name} value={name}>
                  Model: {name}
                </option>
              ))}
            </select>
          )}
        </div>

        {exercise && (
          <ExerciseCard
            exercise={exercise}
            canOpen={Boolean(me?.is_admin || docs.find((doc) => doc.id === exercise.document_id)?.shared)}
            onOpenPage={(id, page, title) => {
              setPdfDocId(id);
              setPdfPage(page);
              setPdfTitle(title);
            }}
          />
        )}

        <div>
          {messages.length === 0 && !busy && (
            <p className="empty">
              {exerciseId
                ? 'Write your attempt. The tutor compares it with the printed solution and gives hints, not the answer.'
                : 'Ask a question. Cited pages open in the textbook.'}
            </p>
          )}
          {messages.map((message, index) => (
            <div
              key={index}
              ref={message.role === 'user' ? lastQuestion : undefined}
              className={message.role === 'user' ? 'turn turn-user' : 'turn'}
            >
              <span className="visually-hidden">{message.role === 'user' ? 'You:' : 'OpenBook:'}</span>
              {message.role === 'assistant' ? (
                <AnswerBlock
                  text={message.content}
                  sources={message.sources ?? []}
                  citationErrors={message.citationErrors}
                  onOpenPage={(docId, page) => {
                    const match = (message.sources ?? []).find((source) => source.document_id === docId) ?? message.sources?.[0];
                    if (match) openPdf({ ...match, document_id: docId }, page);
                  }}
                />
              ) : (
                <p>{message.content}</p>
              )}
              {message.role === 'assistant' && (message.sources?.length ?? 0) > 0 && (
                <div className="sources-list">
                  {message.sources!.map((source, sourceIndex) => (
                    <button
                      key={`${source.document_id}-${source.page_number}-${sourceIndex}`}
                      type="button"
                      className="source-item"
                      onClick={() => openPdf(source)}
                    >
                      <div className="source-item-title">
                        {source.document_title || 'Source'}, p. {source.page_number}
                      </div>
                      <div className="source-excerpt"><MathText text={source.text} inline /></div>
                    </button>
                  ))}
                </div>
              )}
            </div>
          ))}
          {busy && <p className="loading">Searching the textbooks…</p>}
          {error && <p className="error-text">{error}</p>}
        </div>

        <form className="composer" onSubmit={submit}>
          <textarea
            rows={2}
            value={prompt}
            onChange={(event) => setPrompt(event.target.value)}
            placeholder={exerciseId ? 'Your attempt, or ask for a hint' : 'Ask a follow-up'}
            aria-label="Your message"
            onKeyDown={(event) => {
              if (event.key === 'Enter' && !event.shiftKey) {
                event.preventDefault();
                void ask(prompt, true);
              }
            }}
          />
          <button type="submit" className="btn btn-primary" disabled={busy || !prompt.trim() || Boolean(exerciseId && !exercise)}>
            {busy ? 'Working…' : 'Ask'}
          </button>
        </form>
      </div>

      <div className="study-page">
        <div className="section-label">{pdfTitle || 'Textbook'}</div>
        {pdfDocId ? (
          <PdfViewer documentId={pdfDocId} page={pdfPage} onPageChange={setPdfPage} />
        ) : (
          <p className="empty">The cited page opens here.</p>
        )}
      </div>
    </div>
  );
}
