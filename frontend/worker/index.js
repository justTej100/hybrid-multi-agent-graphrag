// Cloudflare Worker for OpenBook: API paths go to the FastAPI backend on Render,
// everything else is the React build (wrangler's `assets`).
// Keep API_PATHS in step with `run_worker_first` in wrangler.jsonc.
// tests/unit/test_worker_routes.py checks both against the backend's routes.
const API_PATHS = [
  /^\/(auth|documents|sessions|exercises)(\/|$)/, // /auth/google, /documents/<id>/file, /sessions, /exercises/<id>/solution
  /^\/(me|logout|health|chat|search)$/,
  /^\/(graph|flashcards|admin)\/.+/, // /graph/data, /flashcards/offers, /admin/stats; /graph alone is a page
];

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (!API_PATHS.some((pattern) => pattern.test(url.pathname))) {
      return env.ASSETS.fetch(request); // a page: the SPA fallback returns index.html
    }

    // Tell the backend who the visitor is. The secret proves the header came from
    // this Worker, so whatever the browser sent under these names is replaced.
    const headers = new Headers(request.headers);
    headers.delete('X-OpenBook-Client-IP');
    headers.delete('X-OpenBook-Proxy-Secret');
    const visitor = request.headers.get('CF-Connecting-IP');
    if (visitor && env.PROXY_SECRET) {
      headers.set('X-OpenBook-Client-IP', visitor);
      headers.set('X-OpenBook-Proxy-Secret', env.PROXY_SECRET);
    }

    // Same method, cookies and body. Redirects such as the Google sign-in go
    // back to the browser instead of being followed here.
    const target = new URL(url.pathname + url.search, env.API_ORIGIN);
    return fetch(new Request(target, request), { headers, redirect: 'manual' });
  },
};
