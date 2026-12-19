const API_PATHS = [
  /^\/(auth|documents|sessions|exercises)(\/|$)/,
  /^\/(me|logout|health|chat|search)$/,
  /^\/(graph|flashcards|admin)\/.+/,
];

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (!API_PATHS.some((pattern) => pattern.test(url.pathname))) {
      return env.ASSETS.fetch(request);
    }

    const headers = new Headers(request.headers);
    headers.delete('X-OpenBook-Client-IP');
    headers.delete('X-OpenBook-Proxy-Secret');
    const visitor = request.headers.get('CF-Connecting-IP');
    if (visitor && env.PROXY_SECRET) {
      headers.set('X-OpenBook-Client-IP', visitor);
      headers.set('X-OpenBook-Proxy-Secret', env.PROXY_SECRET);
    }

    const target = new URL(url.pathname + url.search, env.API_ORIGIN);
    return fetch(new Request(target, request), { headers, redirect: 'manual' });
  },
};
