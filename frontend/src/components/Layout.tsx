import { NavLink, useLocation } from 'react-router-dom';
import { MeProvider, useMe, useMeLoaded } from '../me';
import { signInUrl } from '../signIn';
import { useTheme } from '../theme';
import Contents from './Contents';
import { ColoursIcon, GitHubIcon, GoogleIcon } from './MenuIcons';
import Waking from './Waking';

const REPO_URL = 'https://github.com/justTej100/hybrid-multi-agent-graphrag';

/** Until the server has said who is signed in. */
function WakingNotice() {
  return useMeLoaded() ? null : <Waking />;
}

function NavBar() {
  const me = useMe();
  const loaded = useMeLoaded();
  const location = useLocation();
  const [dark, toggleTheme] = useTheme();
  const link = ({ isActive }: { isActive: boolean }) => (isActive ? 'active' : '');

  return (
    <nav className="nav">
      <p className="nav-logo">OpenBook</p>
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
      <Contents />
      <div className="nav-account">
        <button type="button" onClick={toggleTheme}>
          <ColoursIcon />
          {dark ? 'Day colours' : 'Night colours'}
        </button>
        <a href={REPO_URL} target="_blank" rel="noreferrer">
          <GitHubIcon />
          View source on GitHub
        </a>
        {loaded && !me && (
          <a href={signInUrl(location)}>
            <GoogleIcon />
            Sign in with Google
          </a>
        )}
        {me && (
          <span className="nav-user" title={me.email}>
            {me.is_admin ? me.email : 'Guest (rate limited)'}
          </span>
        )}
        {me && <a href="/logout">Logout</a>}
      </div>
    </nav>
  );
}

type Props = {
  children: React.ReactNode;
  /** Let the page fill the whole window beside the menu, with no padding or width limit (the graph). */
  full?: boolean;
};

export default function Layout({ children, full = false }: Props) {
  return (
    <MeProvider>
      <div className={full ? 'app-shell app-shell-full' : 'app-shell'}>
        <NavBar />
        <main className={full ? 'main main-full' : 'main'}>
          <WakingNotice />
          {children}
        </main>
      </div>
    </MeProvider>
  );
}
