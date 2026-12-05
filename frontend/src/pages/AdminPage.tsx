import { Navigate } from 'react-router-dom';
import BookManager from '../components/admin/BookManager';
import DatabasePanel from '../components/admin/DatabasePanel';
import ModelsPanel from '../components/admin/ModelsPanel';
import { useMe, useMeLoaded } from '../me';

/** The admin's tools: upload and manage books, then the models and the database. Anyone else goes back to Home. */
export default function AdminPage() {
  const me = useMe();
  const loaded = useMeLoaded();

  if (!loaded) return <p className="loading">Checking session…</p>;
  if (!me?.is_admin) return <Navigate to="/" replace />;

  return (
    <div className="admin-page">
      <h1 className="page-title">Admin</h1>
      <BookManager manage />
      <section className="admin-db">
        <h2 className="section-title">Models</h2>
        <ModelsPanel />
      </section>
      <section className="admin-db">
        <h2 className="section-title">Database</h2>
        <DatabasePanel />
      </section>
    </div>
  );
}
