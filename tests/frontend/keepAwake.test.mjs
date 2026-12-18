import assert from 'node:assert/strict';
import { test } from 'node:test';
import { GONE_AFTER, PING_EVERY, keepAwake } from '../../frontend/src/keepAwake.ts';

const MINUTE = 60_000;

/** A page whose clock the test turns. */
function start(t, ping = async () => {}) {
  t.mock.timers.enable({ apis: ['setInterval', 'Date'], now: 1_000_000 });
  const page = Object.assign(new EventTarget(), { visibilityState: 'visible' });
  const state = { pings: 0 };
  const stop = keepAwake(page, () => { state.pings += 1; return ping(); });
  const wait = (minutes, busy = false) => {
    for (let i = 0; i < minutes; i += 1) {
      if (busy) page.dispatchEvent(new Event('scroll'));
      t.mock.timers.tick(MINUTE);
    }
  };
  const show = (value) => { page.visibilityState = value; page.dispatchEvent(new Event('visibilitychange')); };
  return { state, stop, wait, show, page };
}

test('someone using the site keeps the server awake, well inside its 15 minutes', (t) => {
  const { state, wait, stop } = start(t);
  assert.ok(PING_EVERY < 15 * MINUTE);
  wait(9, true);
  assert.equal(state.pings, 0);
  wait(51, true);
  assert.equal(state.pings, 6);
  stop();
  wait(60, true);
  assert.equal(state.pings, 6);
});

test('a tab in the background sends nothing, and coming back wakes the server at once', (t) => {
  const { state, wait, show, stop } = start(t);
  show('hidden');
  wait(120);
  assert.equal(state.pings, 0);
  show('visible');
  assert.equal(state.pings, 1);
  show('hidden');
  show('visible');
  assert.equal(state.pings, 1);
  stop();
});

test('an open tab with nobody there lets the server sleep', (t) => {
  const { state, wait, page, stop } = start(t);
  wait(8 * 60);
  assert.equal(state.pings, GONE_AFTER / PING_EVERY - 1);
  page.dispatchEvent(new Event('pointermove'));
  assert.equal(state.pings, 3);
  stop();
});

test('a failed ping is quiet, and the next one is still sent', (t) => {
  const { state, wait, stop } = start(t, () => Promise.reject(new Error('offline')));
  wait(20, true);
  assert.equal(state.pings, 2);
  stop();
});
