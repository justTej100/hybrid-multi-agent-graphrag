/**
 * Suggests which pages of a textbook are not worth studying: cover, contents, references, index
 * and so on. Plain rules over each page's text and the PDF's outline, no AI.
 *
 * The rules prefer to miss a page than to drop a useful one. Prefaces, introductions, glossaries,
 * appendices, exercises and answers are never suggested, and the person has the last word anyway.
 */

/** One page's text, line by line, top to bottom. */
export type PageLines = string[];
/** An entry of the PDF's outline (its bookmarks). `level` is 0 for the outermost entries. */
export type OutlineEntry = { title: string; page: number; level: number };
/** Page number to a short reason. */
export type Suggestions = Map<number, string>;

type Kind = 'dedication' | 'acknowledgements' | 'contents' | 'lists' | 'references' | 'index' | 'author';

const REASONS: Record<Kind, string> = {
  dedication: 'Dedication',
  acknowledgements: 'Acknowledgements',
  contents: 'Table of contents',
  lists: 'List of figures or tables',
  references: 'References',
  index: 'Index',
  author: 'About the author',
};

const HEADINGS: [Kind, RegExp][] = [
  ['dedication', /^dedications?$/],
  ['acknowledgements', /^acknowledge?ments?$/],
  ['contents', /^((brief|detailed|short|full) )?(table of )?contents( in (brief|detail))?$/],
  ['lists', /^(list of )?(figures|tables|illustrations|figures and tables|tables and figures)$/],
  ['references', /^(references|bibliography|works cited|literature cited|references and bibliography)$/],
  ['index', /^((subject|general|author|name) )?index$/],
  ['author', /^(about the (authors?|editors?)|author biograph(y|ies)|colophon)$/],
];

const KEEP =
  /^(preface|foreword|prologue|introduction|glossary|summary|exercises|problems|review questions|appendix|answers?|solutions?|answer key|hints)\b/;
const CHAPTER = /^(chapter|part|unit|module|appendix)\s+([0-9]{1,3}|[ivxl]{1,6}|[a-z]|one|two|three|four|five|six|seven|eight|nine|ten)\b/;

const BLANK_CHARS = 20;
/** A cover or title page has less text than this. */
const COVER_CHARS = 300;
/** The last page of a reference list can be this short. */
const SHORT_CHARS = 600;
const TOP_LINES = 3;

/** Lower case, single spaces, and no leading section number ("12.4 References"). */
function plain(line: string): string {
  return line.trim().replace(/\s+/g, ' ').toLowerCase().replace(/^\d+(\.\d+)*\.?\s+(?=[a-z])/, '');
}

function headingKind(line: string): Kind | undefined {
  const text = plain(line);
  if (text.length > 40) return undefined;
  return HEADINGS.find(([, pattern]) => pattern.test(text))?.[0];
}

class Book {
  readonly count: number;
  private readonly filled: string[][];
  private readonly outline: OutlineEntry[];

  constructor(pages: PageLines[], outline: OutlineEntry[]) {
    this.count = pages.length;
    this.filled = pages.map((lines) => lines.map((line) => line.trim()).filter(Boolean));
    this.outline = outline
      .filter((entry) => entry.page >= 1 && entry.page <= pages.length)
      .map((entry, index) => ({ entry, index }))
      .sort((a, b) => a.entry.page - b.entry.page || a.index - b.index)
      .map(({ entry }) => entry);
  }

  lines(page: number): string[] {
    return this.filled[page - 1] ?? [];
  }

  chars(page: number): number {
    return this.lines(page).reduce((sum, line) => sum + line.length, 0);
  }

  /** The first lines that are more than a page number. */
  top(page: number): string[] {
    return this.lines(page)
      .filter((line) => !/^[\divxlc|\s]+$/i.test(line))
      .slice(0, TOP_LINES)
      .map(plain);
  }

  sections(): OutlineEntry[] {
    return this.outline;
  }

  /** Whether a new chapter, part or other kept section begins at the top of this page. */
  startsKept(page: number): boolean {
    if (this.top(page).some((line) => line.length < 60 && (KEEP.test(line) || CHAPTER.test(line)))) return true;
    return this.outline.some((entry) => entry.page === page && KEEP.test(plain(entry.title)));
  }

  /** Whether the outline puts the start of a chapter or part here. */
  startsChapter(page: number): boolean {
    return (
      this.top(page).some((line) => line.length < 60 && CHAPTER.test(line)) ||
      this.outline.some((entry) => entry.page === page && (entry.level === 0 || CHAPTER.test(plain(entry.title))))
    );
  }

  /** The share of lines on a page that match. */
  share(page: number, pattern: RegExp): number {
    const lines = this.lines(page);
    return lines.length ? lines.filter((line) => pattern.test(line)).length / lines.length : 0;
  }
}

/** "[12] Author: ..., 2009", "12. Author", a year in brackets, a DOI or a web address. */
const REFERENCE_LINE = /^\[\d{1,3}\]|^\d{1,3}\.\s+[A-Z]|\b(19|20)\d\d[a-z]?\b[).,]|\bdoi\b|https?:\/\/|\bpp?\.\s?\d+|\bet al\b/i;
/** "binary search, 45, 112-114". */
const INDEX_LINE = /,\s*\d{1,4}([-\u2013]\d{1,4})?\s*$|^\d{1,4}([-\u2013,]\s*\d{1,4})*$|\bsee( also)?\b/i;
/** "Growing plants . . . . 45", or the number on a line of its own. */
const CONTENTS_LINE = /(\.\s*){3,}|\s(\d{1,4}|[ivxl]+)\s*$|^\d{1,4}$/;

function looksLikeReferences(book: Book, page: number): boolean {
  const matches = book.lines(page).filter((line) => REFERENCE_LINE.test(line)).length;
  return matches >= 3 || (matches >= 1 && book.chars(page) < SHORT_CHARS);
}

const LOOKS: Partial<Record<Kind, (book: Book, page: number) => boolean>> = {
  references: looksLikeReferences,
  index: (book, page) => book.share(page, INDEX_LINE) >= 0.25,
  contents: (book, page) => book.share(page, CONTENTS_LINE) >= 0.25,
  lists: (book, page) => book.share(page, CONTENTS_LINE) >= 0.2,
};
/** How far each kind may run when nothing else says where it ends. */
const MAX_PAGES: Record<Kind, number> = {
  dedication: 1,
  acknowledgements: 4,
  contents: 40,
  lists: 20,
  references: 60,
  index: 80,
  author: 2,
};

/** Front matter is only looked for near the front, and an index only near the back. */
function plausiblePlace(book: Book, kind: Kind, page: number): boolean {
  const early = page <= Math.max(12, book.count * 0.12);
  const late = page > book.count * 0.7;
  if (kind === 'contents' || kind === 'lists') return early;
  if (kind === 'index') return late;
  if (kind === 'references') return true;
  return early || late;
}

function markSection(book: Book, found: Suggestions, kind: Kind, page: number, atTop: boolean, end: number | null) {
  // A heading further down shares its page with other text, such as a chapter's summary. Keep that page.
  const first = atTop ? page : page + 1;
  const last = Math.min(book.count, end ?? book.count, page + MAX_PAGES[kind] - 1 + (atTop ? 0 : 1));
  const looks = LOOKS[kind];
  // Without an outline or a telltale layout there is no way to know where the section ends.
  const sure = end !== null || looks;
  for (let current = first; current <= last; current++) {
    if (current !== page && (book.startsKept(current) || book.startsChapter(current))) break;
    if (current !== page && !sure) break;
    if (looks && !looks(book, current) && (kind === 'references' || end === null) && current !== page) break;
    if (!found.has(current)) found.set(current, REASONS[kind]);
  }
}

function suggestFront(book: Book, found: Suggestions) {
  if (book.count < 10) return;
  let copyright = 0;
  for (let page = 1; page <= Math.min(12, book.count); page++) {
    const text = book.lines(page).join(' ').toLowerCase();
    const signs = [/copyright|©/, /all rights reserved/, /\bisbn\b/, /library of congress|cataloging/, /printed in|first (published|edition)|printing/];
    if (signs.filter((sign) => sign.test(text)).length >= 2) {
      copyright = page;
      found.set(page, 'Copyright');
      break;
    }
  }
  if (book.chars(1) < COVER_CHARS && !book.startsKept(1)) found.set(1, 'Cover');
  for (let page = 2; page < copyright; page++) {
    if (book.chars(page) < COVER_CHARS && !book.startsKept(page)) found.set(page, 'Title page');
  }
}

export function suggestSkips(pages: PageLines[], outline: OutlineEntry[] = []): Suggestions {
  const book = new Book(pages, outline);
  const found: Suggestions = new Map();
  const blank = pages.map((_, index) => index + 1).filter((page) => book.chars(page) < BLANK_CHARS);
  // A scan has no text at all. Nothing can be said about its pages.
  if (blank.length * 2 > pages.length) return found;

  suggestFront(book, found);

  const sections = book.sections();
  sections.forEach((entry, index) => {
    const kind = headingKind(entry.title);
    if (!kind || !plausiblePlace(book, kind, entry.page)) return;
    const next = sections.slice(index + 1).find((later) => later.level <= entry.level);
    const atTop = book.top(entry.page).some((line) => headingKind(line) === kind) || !headingOn(book, entry.page, kind);
    markSection(book, found, kind, entry.page, atTop, next ? Math.max(entry.page, next.page - 1) : null);
  });

  for (let page = 1; page <= book.count; page++) {
    if (found.has(page)) continue;
    const top = book.top(page);
    for (const kind of new Set(book.lines(page).map(headingKind))) {
      if (!kind || !plausiblePlace(book, kind, page)) continue;
      const atTop = top.some((line) => headingKind(line) === kind);
      // Only references may start halfway down a page: they often follow a chapter's summary.
      if (atTop || kind === 'references') markSection(book, found, kind, page, atTop, null);
    }
  }

  for (const page of [...found.keys()]) if (found.get(page) !== 'Cover' && book.startsKept(page)) found.delete(page);
  for (const page of blank) if (!found.has(page)) found.set(page, 'Almost no text');
  return found.size < pages.length ? new Map([...found].sort(([a], [b]) => a - b)) : new Map();
}

function headingOn(book: Book, page: number, kind: Kind): boolean {
  return book.lines(page).some((line) => headingKind(line) === kind);
}

const SOLUTIONS =
  /^(appendix \w+[:.]? )?((exercise|problem) (solutions|answers)|answer key|((hints and|selected) )?(solutions|answers)( (to|for) .{0,40}(exercises|problems|questions))?)$/;
/** "3. ", "3.2 ", "Solution 3". */
const ITEM = /^(\d{1,3}(\.\d{1,3})?[.)]|\d{1,3}\.\d{1,3}\s|(solution|answer|exercise|problem|question|q|a)\.?\s?\d)/i;
/** What can follow the solutions at the back of a book. */
const AFTER = /^(appendix|glossary|index|bibliography|references|about the|colophon)\b/;
/** A long solution can fill a page or two on which no new one starts. */
const PAGES_WITHOUT_ITEM = 2;

/**
 * Pages with printed solutions to exercises: a heading that says so, with numbered items under it, and the
 * pages after it for as long as the items go on.
 */
export function suggestSolutions(pages: PageLines[], outline: OutlineEntry[] = [], skipped: Suggestions = new Map()): Suggestions {
  const book = new Book(pages, outline);
  const found: Suggestions = new Map();
  const items = (page: number) => book.lines(page).filter((line) => ITEM.test(line)).length;
  const heading = (page: number) => book.lines(page).findIndex((line) => SOLUTIONS.test(plain(line)));
  const sections = book.sections();

  for (let page = 1; page <= book.count; page++) {
    const at = heading(page);
    if (at < 0 || found.has(page) || skipped.has(page)) continue;
    const below = book.lines(page).slice(at + 1).filter((line) => ITEM.test(line)).length;
    // "Solutions" is also a word in chemistry, and a contents page lists the heading.
    if (!below && !(page < book.count && items(page + 1))) continue;
    const index = sections.findIndex((entry) => entry.page === page && SOLUTIONS.test(plain(entry.title)));
    const next = index < 0 ? undefined : sections.slice(index + 1).find((entry) => entry.level <= sections[index].level);
    const end = next ? Math.max(page, next.page - 1) : null;

    let last = page;
    for (let current = page + 1; current <= (end ?? book.count); current++) {
      const top = book.top(current);
      const continues = top.some((line) => SOLUTIONS.test(line));
      if (skipped.has(current) || (!continues && top.some((line) => line.length < 60 && AFTER.test(line)))) break;
      if (end === null) {
        // A chapter that opens without items is the next chapter, not the solutions of one.
        if (!continues && !items(current) && book.startsChapter(current)) break;
        if (current - last > PAGES_WITHOUT_ITEM) break;
        if (items(current) || continues) last = current;
      } else last = current;
    }
    for (let current = page; current <= last; current++) found.set(current, 'Solutions');
  }
  return found.size < pages.length ? found : new Map();
}
