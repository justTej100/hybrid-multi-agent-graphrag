import { NavLink } from 'react-router-dom';
import { MeProvider, useMe, useMeLoaded } from '../me';

function NavBar() {
  const me = useMe();
  const loaded = useMeLoaded();
  const link = ({ isActive }: { isActive: boolean }) => (isActive ? 'active' : '');

  return (
    <nav className="nav">
      <span className="nav-brand">ARGUS</span>
      <div className="nav-links">
        <NavLink to="/" end className={link}>
          Home
        </NavLink>
        <NavLink to="/graph" className={link}>
          Graph
        </NavLink>
        {me && (
          <NavLink to="/tutor" className={link}>
            Tutor
          </NavLink>
        )}
        {me?.is_admin && (
          <NavLink to="/admin" className={link}>
            Admin
          </NavLink>
        )}
        {me && (
          <span className="nav-user" title={me.email}>
            {me.is_admin ? me.email : 'Guest (rate limited)'}
          </span>
        )}
        {me && <a href="/logout">Logout</a>}
        {loaded && !me && (
          <NavLink to="/login" className={link}>
            Sign in
          </NavLink>
        )}
      </div>
    </nav>
  );
}

export default function Layout({ children }: { children: React.ReactNode }) {
  return (
    <MeProvider>
      <div className="app-shell">
        <NavBar />
        <main className="main">{children}</main>
      </div>
    </MeProvider>
  );
}
