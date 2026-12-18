// Joining the lines of a PDF. The text is made up.
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { flow } from '../../frontend/src/exerciseText.ts';

test('wrapped lines are joined and split words mended', () => {
  assert.equal(flow('Why do roots grow towards water even when the soil is al\u2010\nready wet, and what makes them stop at\nthe end?'),
    'Why do roots grow towards water even when the soil is already wet, and what makes them stop at the end?');
});

test('lists and short lines keep their own line', () => {
  assert.equal(flow('Answer both parts of this question in full:\na. What is a leaf?\nb. What is a root?'),
    'Answer both parts of this question in full:\na. What is a leaf?\nb. What is a root?');
  assert.equal(flow('x = 2\ny = 3'), 'x = 2\ny = 3');
});
