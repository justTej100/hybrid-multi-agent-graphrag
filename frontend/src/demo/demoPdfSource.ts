/**
 * Stands in for pagePicker/pdfSource in the demo: whatever file is chosen, it
 * shows the same invented 64-page book. The suggestions are worked out by the
 * app's own rules from this made-up text.
 */
import type { OpenPdf } from '../pagePicker/pdfSource';
import type { OutlineEntry } from '../pagePicker/suggestions';

const PAGES = 64;
const CHAPTERS: [number, string][] = [
  [9, 'Leaves'],
  [22, 'Roots'],
  [36, 'Flowers'],
  [48, 'Seeds'],
];
const PARTS = ['leaf', 'root', 'stem', 'petal', 'seed', 'bud'];

function prose(page: number): string[] {
  return Array.from({ length: 16 }, (_, i) => `The ${PARTS[(page + i) % 6]} grows towards the ${PARTS[(page * 5 + i) % 6]} when the soil is warm and wet`);
}

const references = (from: number) =>
  Array.from({ length: 11 }, (_, i) => `[${from + i}] A. Sample and B. Example: On growing ${PARTS[i % 6]}s, Invented Journal, 2011.`);

const questions = PARTS.map((part, i) => `${i + 1}. What does the ${part} do for the rest of the plant?`);
const answers = PARTS.map((part, i) => `${i + 1}. The ${part} keeps the plant alive in its own way.`);

const SPECIAL: Record<number, string[]> = {
  1: ['Sample Botany'],
  2: ['Sample Botany', 'An invented textbook', 'A. Sample'],
  3: ['Copyright 2026 A. Sample', 'All rights reserved.', 'ISBN 000-0-00-000000-0'],
  4: ['Dedication', 'For the houseplants'],
  5: ['Contents', ...CHAPTERS.flatMap(([page, name], i) => [`${i + 1}. ${name} . . . . . . ${page}`, `Growing well . . . . . . ${page + 4}`, `Summary . . . . . . ${page + 10}`])],
  6: ['Preface', ...prose(6)],
  7: ['Acknowledgements', 'Thank you to everyone who watered the plants while this was written.'],
  8: [],
  20: ['Summary', ...prose(20).slice(4), 'References', ...references(1).slice(0, 2)],
  21: references(3),
  47: ['References', ...references(20)],
  35: ['Exercises', ...questions],
  58: ['Exercise Solutions', 'Chapter 1: Leaves', ...answers, 'Chapter 2: Roots', ...answers],
  59: ['Chapter 3: Flowers', ...answers, 'Chapter 4: Seeds', ...answers],
  60: ['Glossary', ...prose(60)],
  61: ['Bibliography', ...references(40)],
  62: ['Index', ...Array.from({ length: 18 }, (_, i) => `${PARTS[i % 6]} care, ${i + 9}, ${i + 30}`)],
  63: Array.from({ length: 18 }, (_, i) => `${PARTS[i % 6]} types, ${i + 12}`),
  64: ['About the Author', 'A. Sample does not exist.'],
};

function linesOf(page: number): string[] {
  const chapter = CHAPTERS.findIndex(([start]) => start === page);
  if (chapter >= 0) return [`Chapter ${chapter + 1}`, CHAPTERS[chapter][1], ...prose(page).slice(4)];
  return SPECIAL[page] ?? prose(page);
}

export async function openPdf(): Promise<OpenPdf> {
  const outline: OutlineEntry[] = CHAPTERS.map(([page, title], i) => ({ title: `Chapter ${i + 1}. ${title}`, page, level: 0 }));
  return {
    pageCount: PAGES,
    outline: async () => outline,
    lines: async (page) => linesOf(page),
    async draw(page, canvas, width) {
      canvas.width = width;
      canvas.height = Math.round(width * 1.3);
      const ctx = canvas.getContext('2d');
      if (!ctx) return;
      ctx.fillStyle = '#fff';
      ctx.fillRect(0, 0, canvas.width, canvas.height);
      const lines = linesOf(page);
      const short = lines.length < 5;
      lines.forEach((line, i) => {
        const heading = line.length < 24 && (i < 2 || line === 'References' || line.startsWith('Chapter '));
        ctx.fillStyle = heading ? '#111' : '#777';
        ctx.font = `${heading ? 'bold 8px' : '4.5px'} Inter, sans-serif`;
        ctx.fillText(line, 9, (short ? 46 : 15) + i * (short ? 13 : 8), width - 18);
      });
      ctx.fillStyle = '#777';
      ctx.font = '5px Inter, sans-serif';
      ctx.fillText(String(page), width / 2, canvas.height - 5);
    },
    close: () => undefined,
  };
}
