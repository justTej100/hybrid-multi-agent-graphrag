import type { ReactNode } from 'react';
import { Navigate, Route, Routes, useLocation } from 'react-router-dom';
import Layout from './components/Layout';
import ProtectedRoute from './components/ProtectedRoute';
import GraphPage from './pages/GraphPage';
import HomePage from './pages/HomePage';
import AdminPage from './pages/AdminPage';
import PdfPage from './pages/PdfPage';
import TutorPage from './pages/TutorPage';

function screen(page: ReactNode) {
  return (
    <ProtectedRoute>
      <Layout>{page}</Layout>
    </ProtectedRoute>
  );
}

/** Pages anyone can open, signed in or not. `full` fills the window beside the menu. */
function publicScreen(page: ReactNode, full = false) {
  return <Layout full={full}>{page}</Layout>;
}

/** Sign-in lives on Home now. /login still works, and keeps ?error= from a failed Google sign-in. */
function ToHome() {
  return <Navigate to={`/${useLocation().search}`} replace />;
}

/** Old addresses (/study, /quiz, /flashcards, /library) open the matching Tutor tab, keeping ?q= and ?document=. */
function ToTutor({ tab }: { tab?: string }) {
  const params = new URLSearchParams(useLocation().search);
  if (tab) params.set('tab', tab);
  const query = params.toString();
  return <Navigate to={`/tutor${query ? `?${query}` : ''}`} replace />;
}

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<ToHome />} />
      <Route path="/" element={publicScreen(<HomePage />)} />
      <Route path="/graph" element={publicScreen(<GraphPage />, true)} />
      <Route path="/tutor" element={screen(<TutorPage />)} />
      <Route path="/admin" element={screen(<AdminPage />)} />
      <Route path="/pdf/:documentId" element={screen(<PdfPage />)} />
      <Route path="/study" element={<ToTutor />} />
      <Route path="/quiz" element={<ToTutor tab="quiz" />} />
      <Route path="/flashcards" element={<ToTutor tab="flashcards" />} />
      <Route path="/library" element={<ToTutor tab="books" />} />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
