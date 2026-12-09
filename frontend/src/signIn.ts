/**
 * The Google sign-in link, asking to come back to the page the visitor wanted: ProtectedRoute puts
 * it in the router state, and a failed sign-in brings it back in ?next=. The backend decides whether
 * it is safe to return to (safe_next in backend/api/routers/auth.py).
 */
export function signInUrl({ state, search }: { state: unknown; search: string }): string {
  const from = (state as { from?: unknown } | null)?.from ?? new URLSearchParams(search).get('next');
  return typeof from === 'string' && from.startsWith('/') && from !== '/'
    ? `/auth/google?next=${encodeURIComponent(from)}`
    : '/auth/google';
}
