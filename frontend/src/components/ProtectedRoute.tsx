import { useEffect, useState, type ReactNode } from 'react';
import { Navigate, useLocation } from 'react-router-dom';
import { findSession, type MeResponse } from '../api';
import { SignedIn } from '../me';
import Waking from './Waking';

type Props = { children: ReactNode };

export default function ProtectedRoute({ children }: Props) {
  const [status, setStatus] = useState<'loading' | 'denied' | 'offline' | MeResponse>('loading');
  const [attempt, setAttempt] = useState(0);
  const location = useLocation();

  useEffect(() => {
    let cancelled = false;
    findSession()
      .then((me) => {
        if (!cancelled) setStatus(me ?? 'denied');
      })
      .catch(() => {
        if (!cancelled) setStatus('offline');
      });
    return () => {
      cancelled = true;
    };
  }, [attempt]);

  if (status === 'loading') {
    return (
      <div className="main loading">
        Checking session…
        <Waking />
      </div>
    );
  }
  if (status === 'offline') {
    return (
      <div className="main" role="alert">
        <p>OpenBook could not be reached. Check your connection and try again.</p>
        <button
          type="button"
          className="btn"
          onClick={() => {
            setStatus('loading');
            setAttempt((count) => count + 1);
          }}
        >
          Try again
        </button>
      </div>
    );
  }
  if (status === 'denied') {
    return <Navigate to="/" replace state={{ from: location.pathname + location.search }} />;
  }
  return <SignedIn me={status}>{children}</SignedIn>;
}
