import { useEffect, type ReactNode } from 'react';
import { Navigate, Route, Routes, useLocation } from 'react-router-dom';
import Layout from './components/Layout';
import ProtectedRoute from './components/ProtectedRoute';
import { lazyPart } from './lazyPart';
import HomePage from './pages/HomePage';

const GraphPage = lazyPart(() => import('./pages/GraphPage'));
const TutorPage = lazyPart(() => import('./pages/TutorPage'));
const AdminPage = lazyPart(() => import('./pages/AdminPage'));
const PdfPage = lazyPart(() => import('./pages/PdfPage'));

const LOAD_OTHER_PAGES_AFTER_MS = 2000;

function PrivateScreen({ page: Page }: { page: typeof TutorPage }) {
  useEffect(() => {
    void Page.load();
  }, [Page]);

  return (
    <ProtectedRoute>
      <Layout>
        <Page />
      </Layout>
    </ProtectedRoute>
  );
}

function publicScreen(page: ReactNode, full = false) {
  return <Layout full={full}>{page}</Layout>;
}

function ToHome() {
  return <Navigate to={`/${useLocation().search}`} replace />;
}

function ToTutor({ tab }: { tab?: string }) {
  const params = new URLSearchParams(useLocation().search);
  if (tab) params.set('tab', tab);
  const query = params.toString();
  return <Navigate to={`/tutor${query ? `?${query}` : ''}`} replace />;
}

export default function App() {
  useEffect(() => {
    const timer = setTimeout(() => {
      void GraphPage.load();
      void TutorPage.load();
    }, LOAD_OTHER_PAGES_AFTER_MS);
    return () => clearTimeout(timer);
  }, []);

  return (
    <Routes>
      <Route path="/login" element={<ToHome />} />
      <Route path="/" element={publicScreen(<HomePage />)} />
      <Route path="/graph" element={publicScreen(<GraphPage />, true)} />
      <Route path="/tutor" element={<PrivateScreen page={TutorPage} />} />
      <Route path="/admin" element={<PrivateScreen page={AdminPage} />} />
      <Route path="/pdf/:documentId" element={<PrivateScreen page={PdfPage} />} />
      <Route path="/study" element={<ToTutor />} />
      <Route path="/quiz" element={<ToTutor tab="quiz" />} />
      <Route path="/flashcards" element={<ToTutor tab="flashcards" />} />
      <Route path="/library" element={<ToTutor tab="books" />} />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
