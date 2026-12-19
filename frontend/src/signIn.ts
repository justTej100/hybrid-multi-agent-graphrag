export function signInUrl({ pathname, state, search }: { pathname: string; state: unknown; search: string }): string {
  const from =
    pathname === '/' ? ((state as { from?: unknown } | null)?.from ?? new URLSearchParams(search).get('next')) : pathname + search;
  return typeof from === 'string' && from.startsWith('/') && from !== '/'
    ? `/auth/google?next=${encodeURIComponent(from)}`
    : '/auth/google';
}
