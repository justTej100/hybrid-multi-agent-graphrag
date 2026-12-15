import { NavLink, useLocation } from 'react-router-dom';
import { MeProvider, useMe, useMeLoaded } from '../me';
import { signInUrl } from '../signIn';
import Waking from './Waking';

/** Until the server has said who is signed in. */
function WakingNotice() {
  return useMeLoaded() ? null : <Waking />;
}

function NavBar() {
  const me = useMe();
  const loaded = useMeLoaded();
  const location = useLocation();
  const link = ({ isActive }: { isActive: boolean }) => (isActive ? 'active' : '');

  return (
    <nav className="nav">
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
      </div>
      <div className="nav-account">
        {me && (
          <span className="nav-user" title={me.email}>
            {me.is_admin ? me.email : 'Guest (rate limited)'}
          </span>
        )}
        {me && <a href="/logout">Logout</a>}
        {loaded && !me && <a href={signInUrl(location)}>Sign in</a>}
      </div>
    </nav>
  );
}

type Props = {
  children: React.ReactNode;
  /** Let the page fill the whole window under the nav, with no padding or width limit (the graph). */
  full?: boolean;
};

export default function Layout({ children, full = false }: Props) {
  return (
    <MeProvider>
      <div className={full ? 'app-shell app-shell-full' : 'app-shell'}>
        <NavBar />
        <WakingNotice />
        <main className={full ? 'main main-full' : 'main'}>{children}</main>
      </div>
    </MeProvider>
  );
}
