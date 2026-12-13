import { useState } from 'react';
import { readAgain } from '../../api';
import type { Document } from '../../types';
import { notRead } from './readAgain';

type Props = {
  doc: Document;
  onClose: () => void;
};

/** Says what reading a book again does, and starts it. */
export default function ReadAgainModal({ doc, onClose }: Props) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const failed = notRead(doc.extraction);

  async function start(onlyFailed: boolean) {
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      await readAgain(doc.id, onlyFailed);
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not start');
      setBusy(false);
    }
  }

  return (
    <div className="modal-overlay" role="dialog" aria-modal="true" aria-labelledby="read-again-title">
      <div className="modal panel">
        <h2 id="read-again-title" className="page-title" style={{ marginBottom: '0.5rem' }}>
          Read «{doc.title}» again?
        </h2>
        <ul className="modal-list">
          <li>Equations, figures and tables are read again. This can take hours for a long book.</li>
          <li>Only pages whose text changes are embedded again.</li>
          <li>The concept graph stays as it is.</li>
          <li>The book can be studied in the meantime. A page keeps its old text until the new one is ready.</li>
        </ul>
        {error && <p className="login-error" role="alert">{error}</p>}
        <div className="modal-actions">
          <button type="button" className="btn btn-ghost" disabled={busy} onClick={onClose}>
            {error ? 'Close' : 'Cancel'}
          </button>
          {failed > 0 && (
            <button type="button" className="btn btn-ghost" disabled={busy} onClick={() => void start(true)}>
              Only the {failed} unread
            </button>
          )}
          <button type="button" className="btn btn-primary" disabled={busy} onClick={() => void start(false)}>
            {busy ? 'Starting…' : 'Read the whole book again'}
          </button>
        </div>
      </div>
    </div>
  );
}
