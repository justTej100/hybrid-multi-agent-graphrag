/**
 * The Google sign-in link, asking to come back to the page the visitor is on. On Home that is the page
 * they wanted before: ProtectedRoute puts it in the router state, and a failed sign-in brings it back
 * in ?next=. Takes the router's location. The backend decides whether
 * it is safe to return to (safe_next in backend/api/routers/auth.py).
 */
export function signInUrl({ pathname, state, search }: { pathname: string; state: unknown; search: string }): string {
  const from =
    pathname === '/' ? ((state as { from?: unknown } | null)?.from ?? new URLSearchParams(search).get('next')) : pathname + search;
  return typeof from === 'string' && from.startsWith('/') && from !== '/'
    ? `/auth/google?next=${encodeURIComponent(from)}`
    : '/auth/google';
}
