// Page suggestions and ranges. Every page here is made up.
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { formatRanges, parseRanges } from '../../frontend/src/pagePicker/ranges.ts';
import { suggestSkips, suggestSolutions } from '../../frontend/src/pagePicker/suggestions.ts';

const WORDS = 'soil light water root leaf stem seed bloom frost shade'.split(' ');
/** An ordinary page: running header, ten lines of prose, page number. */
const prose = (n) => [
  `Growing Things | ${n}`,
  ...Array.from({ length: 10 }, (_, i) => `The ${WORDS[(n + i) % 10]} needs more ${WORDS[(n * 3 + i) % 10]} than the ${WORDS[(n * 7 + i) % 10]} in a dry year`),
  String(n),
];
const reference = (n) => `[${n}] A. Gardener and B. Digger: "On ${WORDS[n % 10]}," Journal of Gardens, volume ${n}, 2009.`;
const references = (from) => Array.from({ length: 12 }, (_, i) => reference(from + i));
const chapter = (n, title) => [`CHAPTER ${n}`, title, ...prose(n).slice(1)];

/** Page number -> lines; everything else is prose. */
function book(count, special) {
  return Array.from({ length: count }, (_, i) => special[i + 1] ?? prose(i + 1));
}
const suggested = (pages, outline) => Object.fromEntries(suggestSkips(pages, outline));

const FRONT = {
  1: ['Growing Things', 'A. Gardener'],
  2: ['Growing Things', 'Second Edition', 'A. Gardener', 'Shed Press'],
  3: ['Copyright 2020 A. Gardener', 'All rights reserved.', 'ISBN 000-0-00-000000-0'],
  4: ['Dedication', 'For everyone who waters their plants'],
  5: ['Table of Contents', ...Array.from({ length: 12 }, (_, i) => `${i + 1}. Growing ${WORDS[i % 10]} . . . . . ${i * 9 + 9}`)],
  6: Array.from({ length: 14 }, (_, i) => `Pruning ${WORDS[i % 10]} . . . . . ${i * 4 + 120}`),
  7: ['Preface', ...prose(7).slice(1)],
  9: ['Acknowledgments', 'I would like to thank everybody who lent me a spade while I wrote this book.'],
  10: chapter(1, 'Soil'),
};

test('front matter is suggested and the preface stays', () => {
  assert.deepEqual(suggested(book(120, FRONT)), {
    1: 'Cover',
    2: 'Title page',
    3: 'Copyright',
    4: 'Dedication',
    5: 'Table of contents',
    6: 'Table of contents',
    9: 'Acknowledgements',
  });
});

test('back matter is suggested; glossary, appendix and answers stay', () => {
  const pages = book(120, {
    100: ['Appendix A', 'Tools', ...prose(100).slice(1)],
    103: ['Answers to Exercises', '1. Water it, 12', '2. See page 4, 15', '3. Dig, 19'],
    105: ['Glossary', ...prose(105).slice(1)],
    107: ['Bibliography', ...references(1)],
    108: references(20),
    109: ['Index', ...Array.from({ length: 20 }, (_, i) => `${WORDS[i % 10]}, ${i + 3}, ${i + 40}`)],
    110: Array.from({ length: 20 }, (_, i) => `${WORDS[i % 10]} beds, ${i + 9}`),
    111: ['About the Author', 'A. Gardener has a garden and writes about it.'],
    112: [],
  });
  assert.deepEqual(suggested(pages), {
    107: 'References',
    108: 'References',
    109: 'Index',
    110: 'Index',
    111: 'About the author',
    112: 'Almost no text',
  });
});

// References at the end of every chapter, as plain text headings that are not in the outline.
const PER_CHAPTER = {
  10: chapter(1, 'Soil'),
  40: ['Summary', ...prose(40).slice(1), 'References', reference(1), reference(2)],
  41: references(3),
  42: [reference(15)],
  43: chapter(2, 'Light'),
  80: [...prose(80), 'References', reference(1)],
  81: references(2),
  82: ['PART II', 'Weather'],
  83: chapter(3, 'Water'),
  115: ['References', ...references(1)],
  116: references(13),
};

test('references after each chapter are found, and the page they start on stays', () => {
  const expected = { 41: 'References', 42: 'References', 81: 'References', 82: 'Almost no text', 115: 'References', 116: 'References' };
  assert.deepEqual(suggested(book(120, PER_CHAPTER)), expected);
  // The same with an outline that lists only the chapters.
  const outline = [
    { title: 'Chapter 1. Soil', page: 10, level: 0 },
    { title: 'Chapter 2. Light', page: 43, level: 0 },
    { title: 'Part II. Weather', page: 82, level: 0 },
    { title: 'Chapter 3. Water', page: 83, level: 1 },
  ];
  assert.deepEqual(suggested(book(120, PER_CHAPTER), outline), expected);
});

test('references stop at a chapter that is only marked in the outline', () => {
  const pages = book(60, { 20: [...prose(20), 'References', reference(1)], 21: references(2), 22: ['Light', ...references(30), ...prose(22)] });
  assert.deepEqual(suggested(pages, [{ title: 'Light', page: 22, level: 0 }]), { 21: 'References' });
});

test('a References heading followed by ordinary text suggests nothing more', () => {
  assert.deepEqual(suggested(book(60, { 20: [...prose(20), 'References'] })), {});
});

test('a contents page that lists "References" and "Index" is not taken for them', () => {
  const listing = ['Contents', 'Soil', '9', 'References', '40', 'Light', '43', 'References', '80', 'Index', '117'];
  assert.deepEqual(suggested(book(120, { 5: listing })), { 5: 'Table of contents' });
});

test('the outline finds a section whose page has no matching heading', () => {
  const outline = [
    { title: 'Acknowledgements', page: 6, level: 0 },
    { title: 'Introduction', page: 8, level: 0 },
    { title: 'Index', page: 118, level: 0 },
  ];
  assert.deepEqual(suggested(book(120, {}), outline), {
    6: 'Acknowledgements',
    7: 'Acknowledgements',
    118: 'Index',
  });
});

test('a heading halfway down a preface page keeps the page', () => {
  assert.deepEqual(suggested(book(120, { 8: [...prose(8), 'Acknowledgments', 'Thanks to all.'] })), {});
});

test('a scan or an empty file gets no suggestions', () => {
  assert.deepEqual(suggested(Array.from({ length: 30 }, () => [])), {});
  assert.deepEqual(suggested([]), {});
});

test('a thousand pages take well under a second', () => {
  const started = performance.now();
  suggestSkips(book(1000, PER_CHAPTER));
  assert.ok(performance.now() - started < 1000);
});

test('ranges are read and written the way people type them', () => {
  assert.deepEqual(parseRanges('1-3, 7,9 \u2013 10', 12).pages, [1, 2, 3, 7, 9, 10]);
  assert.deepEqual(parseRanges(' ', 12).pages, []);
  assert.deepEqual(parseRanges('3, 2-4', 12).pages, [2, 3, 4]);
  assert.equal(formatRanges([10, 1, 2, 3, 7, 9]), '1-3, 7, 9-10');
  assert.equal(formatRanges([]), '');
  assert.deepEqual(parseRanges(formatRanges([1, 2, 5, 6, 12]), 12).pages, [1, 2, 5, 6, 12]);
});

test('bad ranges say what is wrong', () => {
  assert.match(parseRanges('1-x', 12).error, /"1-x" is not a page/);
  assert.match(parseRanges('0', 12).error, /1-12/);
  assert.match(parseRanges('5-13', 12).error, /1-12/);
  assert.match(parseRanges('9-2', 12).error, /backwards/);
  assert.match(parseRanges('1 2', 12).error, /not a page/);
});

const answers = (from) => Array.from({ length: 8 }, (_, i) => `${from + i}. Water it more`);
const solved = (pages, outline) => [...suggestSolutions(pages, outline, suggestSkips(pages, outline)).keys()];

test('solutions at the back are found up to the next section', () => {
  const pages = book(120, {
    5: ['Table of Contents', 'Exercise Solutions', ...Array.from({ length: 12 }, (_, i) => `${i + 1}. Growing . . . . . ${i * 9 + 9}`)],
    30: ['Exercises', ...answers(1)],
    100: ['APPENDIX A', 'Exercise Solutions', 'Chapter 1: Soil', ...answers(1)],
    101: ['Chapter 2: Light', ...answers(1)],
    103: ['Chapter 3: Water', ...answers(1)], // 102 is one long solution
    104: ['Appendix B', 'Tools', ...answers(1)],
    109: ['Index', ...Array.from({ length: 20 }, (_, i) => `${WORDS[i % 10]}, ${i + 3}, ${i + 40}`)],
  });
  assert.deepEqual(solved(pages), [100, 101, 102, 103]);
});

test('solutions after every chapter are found, and the next chapter is not', () => {
  const pages = book(60, {
    10: chapter(1, 'Soil'),
    20: ['Solutions', ...answers(1)],
    21: chapter(2, 'Light'),
    30: ['Answers to the odd-numbered exercises', ...answers(1)],
    31: chapter(3, 'Water'),
  });
  assert.deepEqual(solved(pages), [20, 30]);
});

test('a chapter about solutions in water is not marked', () => {
  assert.deepEqual(solved(book(60, { 10: chapter(1, 'Solutions'), 11: prose(11) })), []);
});
