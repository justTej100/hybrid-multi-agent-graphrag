import { Navigate } from 'react-router-dom';
import BookManager from '../components/admin/BookManager';
import DatabasePanel from '../components/admin/DatabasePanel';
import ModelsPanel from '../components/admin/ModelsPanel';
import PageHead from '../components/PageHead';
import { useMe, useMeLoaded } from '../me';

/** The admin's tools: upload and manage books, then the models and the database. Anyone else goes back to Home. */
export default function AdminPage() {
  const me = useMe();
  const loaded = useMeLoaded();

  if (!loaded) return <p className="loading">Checking session…</p>;
  if (!me?.is_admin) return <Navigate to="/" replace />;

  return (
    <div>
      <PageHead chapter="Back matter" title="Admin" />
      <BookManager manage />
      <section className="admin-section">
        <h2 className="section-title">Models</h2>
        <ModelsPanel />
      </section>
      <section className="admin-section">
        <h2 className="section-title">Database</h2>
        <DatabasePanel />
      </section>
    </div>
  );
}
