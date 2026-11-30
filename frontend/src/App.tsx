import type { ReactNode } from 'react';
import { Navigate, Route, Routes, useLocation } from 'react-router-dom';
import Layout from './components/Layout';
import ProtectedRoute from './components/ProtectedRoute';
import GraphPage from './pages/GraphPage';
import HomePage from './pages/HomePage';
import AdminPage from './pages/AdminPage';
import LoginPage from './pages/LoginPage';
import TutorPage from './pages/TutorPage';

function screen(page: ReactNode) {
  return (
    <ProtectedRoute>
      <Layout>{page}</Layout>
    </ProtectedRoute>
  );
}

/** Pages anyone can open, signed in or not. */
function publicScreen(page: ReactNode) {
  return <Layout>{page}</Layout>;
}

/** Old addresses (/study, /quiz, /flashcards) open the matching Tutor tab, keeping ?q= and ?document=. */
function ToTutor({ tab }: { tab?: string }) {
  const params = new URLSearchParams(useLocation().search);
  if (tab) params.set('tab', tab);
  const query = params.toString();
  return <Navigate to={`/tutor${query ? `?${query}` : ''}`} replace />;
}

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route path="/" element={publicScreen(<HomePage />)} />
      <Route path="/graph" element={publicScreen(<GraphPage />)} />
      <Route path="/tutor" element={screen(<TutorPage />)} />
      <Route path="/admin" element={screen(<AdminPage />)} />
      <Route path="/study" element={<ToTutor />} />
      <Route path="/quiz" element={<ToTutor tab="quiz" />} />
      <Route path="/flashcards" element={<ToTutor tab="flashcards" />} />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
