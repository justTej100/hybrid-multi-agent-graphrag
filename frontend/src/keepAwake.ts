/**
 * Render's free server sleeps after 15 minutes without a request. While someone is using the
 * site, one small request every 10 minutes keeps it awake. Nobody here means no requests, so it can sleep.
 * "Using" means the tab is in view and there was a click, key, scroll or mouse move in the last half hour.
 */
export const PING_EVERY = 10 * 60_000;
export const GONE_AFTER = 30 * 60_000;
const LOOK_EVERY = 60_000;
const SIGNS_OF_LIFE = ['pointerdown', 'pointermove', 'keydown', 'wheel', 'touchstart', 'scroll'];

const askServer = () => fetch('/health', { credentials: 'omit' });

/** Returns a function that stops it. */
export function keepAwake(page: Document = document, ping: () => Promise<unknown> = askServer): () => void {
  // Opening the site already sent requests, so the first ping can wait.
  let lastPing = Date.now();
  let lastSeen = Date.now();

  function look() {
    const now = Date.now();
    if (page.visibilityState !== 'visible' || now - lastSeen >= GONE_AFTER || now - lastPing < PING_EVERY) return;
    lastPing = now;
    ping().catch(() => undefined); // the next real request will show the problem
  }

  function seen() {
    lastSeen = Date.now();
    look(); // back after a while: start waking the server before the first click needs it
  }

  function shown() {
    if (page.visibilityState === 'visible') seen();
  }

  const timer = setInterval(look, LOOK_EVERY);
  const listen = { capture: true, passive: true };
  SIGNS_OF_LIFE.forEach((name) => page.addEventListener(name, seen, listen));
  page.addEventListener('visibilitychange', shown);
  return () => {
    clearInterval(timer);
    SIGNS_OF_LIFE.forEach((name) => page.removeEventListener(name, seen, listen));
    page.removeEventListener('visibilitychange', shown);
  };
}
