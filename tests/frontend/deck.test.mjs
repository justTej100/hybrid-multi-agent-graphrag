import assert from 'node:assert/strict';
import { test } from 'node:test';
import { readDeck } from '../../frontend/src/components/tutor/deck.ts';

const reply = (items, brief = '{"items": []}', passed = true) => ({ brief, eval: { passed }, structured: { items } });
const hasFront = (card) => Boolean(card.front);

test('a deck with cards has no message', () => {
  const deck = readDeck(reply([{ front: 'a' }, { front: '' }, null]), 'items', hasFront);
  assert.deepEqual(deck, { items: [{ front: 'a' }], message: '', unsure: false });
  assert.equal(readDeck(reply([{ front: 'a' }], '', false), 'items', hasFront).unsure, true);
});

test('an empty deck says why in the words of the reply', () => {
  for (const said of ["Your books don't cover this.", 'No reliable flashcards could be made from your books.']) {
    assert.deepEqual(readDeck(reply([], said), 'items', hasFront), { items: [], message: said, unsure: false });
  }
});

test('an unusable reply is never shown as raw data', () => {
  assert.match(readDeck(reply([{ front: '' }], '{"items": [{}]}'), 'items', hasFront).message, /Try again/);
  assert.match(readDeck({ brief: '', eval: { passed: false }, structured: null }, 'items', hasFront).message, /Try again/);
});
