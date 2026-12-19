export const PING_EVERY = 10 * 60_000;
export const GONE_AFTER = 30 * 60_000;
const LOOK_EVERY = 60_000;
const SIGNS_OF_LIFE = ['pointerdown', 'pointermove', 'keydown', 'wheel', 'touchstart', 'scroll'];

const askServer = () => fetch('/health', { credentials: 'omit' });

export function keepAwake(page: Document = document, ping: () => Promise<unknown> = askServer): () => void {
  let lastPing = Date.now();
  let lastSeen = Date.now();

  function look() {
    const now = Date.now();
    if (page.visibilityState !== 'visible' || now - lastSeen >= GONE_AFTER || now - lastPing < PING_EVERY) return;
    lastPing = now;
    ping().catch(() => undefined);
  }

  function seen() {
    lastSeen = Date.now();
    look();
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
