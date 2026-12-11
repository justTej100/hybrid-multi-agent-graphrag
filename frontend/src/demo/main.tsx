/**
 * Entry point for the UI demo in docs/ui: the real App and pages, with a fake
 * backend (mockApi.ts) and a hash router so the page opens straight from disk.
 * Build it with `npm run build:demo`.
 */
import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { HashRouter, NavLink } from 'react-router-dom';
import App from '../App';
import { currentRole, installMockApi, setRole, type Role } from './mockApi';
import '../styles/global.css';
import './demo.css';

installMockApi();

function switchTo(role: Role, to?: string) {
  setRole(role);
  if (to) window.location.hash = to;
  window.location.reload();
}

// The real app signs in and out with full page loads to the backend; here they switch the demo's role.
document.addEventListener('click', (event) => {
  const link = (event.target as Element).closest?.('a');
  const href = link?.getAttribute('href');
  if (href === '/logout') {
    event.preventDefault();
    switchTo('visitor', '#/');
  } else if (href?.startsWith('/auth/google')) {
    event.preventDefault();
    switchTo('guest', `#${new URL(href, 'http://demo.local').searchParams.get('next') ?? '/'}`);
  }
});

const ROLES: { id: Role; label: string }[] = [
  { id: 'visitor', label: 'Visitor (signed out)' },
  { id: 'guest', label: 'Guest' },
  { id: 'admin', label: 'Admin' },
];

const SCREENS = [
  { to: '/', label: 'Home' },
  { to: '/graph', label: 'Graph' },
  { to: '/tutor', label: 'Tutor: Learn' },
  { to: '/tutor?tab=practice', label: 'Practice' },
  { to: '/tutor?tab=quiz', label: 'Quiz' },
  { to: '/tutor?tab=flashcards', label: 'Flashcards' },
  { to: '/tutor?tab=books', label: 'Books' },
  { to: '/admin', label: 'Admin' },
];

function DemoBar() {
  const role = currentRole();
  return (
    <div className="demo-bar" role="region" aria-label="Demo controls">
      <strong>UI demo · sample data</strong>
      <span className="demo-group">
        View as
        {ROLES.map((item) => (
          <button
            key={item.id}
            type="button"
            className={item.id === role ? 'demo-chip active' : 'demo-chip'}
            onClick={() => switchTo(item.id)}
          >
            {item.label}
          </button>
        ))}
      </span>
      <span className="demo-group">
        Screens
        {SCREENS.map((item) => (
          <NavLink key={item.to} to={item.to} className="demo-chip" end>
            {item.label}
          </NavLink>
        ))}
      </span>
      <span className="demo-tip">Type any question or topic: the answers are canned.</span>
    </div>
  );
}

// ?shot hides the demo bar, for screenshots.
const showBar = !new URLSearchParams(window.location.search).has('shot');

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <HashRouter>
      <App />
      {showBar && <DemoBar />}
    </HashRouter>
  </StrictMode>,
);
