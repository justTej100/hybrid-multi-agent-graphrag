import assert from 'node:assert/strict';
import { test } from 'node:test';
import { isCorrectChoice } from '../../frontend/src/components/tutor/quizAnswer.ts';
import { QUIZ } from '../../frontend/src/demo/sampleData.ts';

test('the right choice is found by its text, whatever spaces surround it', () => {
  const choices = ['spread', ' location ', 'color'];
  assert.deepEqual(choices.map((choice) => isCorrectChoice(choice, 'location')), [false, true, false]);
  assert.equal(isCorrectChoice('spread', 'spread\n'), true);
  assert.equal(isCorrectChoice('Spread', 'spread'), false); // the backend compares case too
});

test('every demo question has exactly one right choice, in the backend format', () => {
  for (const { question, choices, correct_choice } of QUIZ.questions) {
    assert.equal(typeof correct_choice, 'string', question);
    assert.equal(choices.filter((choice) => isCorrectChoice(choice, correct_choice)).length, 1, question);
  }
});
