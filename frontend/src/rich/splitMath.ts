/**
 * Finds maths in text. Maths is \( ... \) inline and \[ ... \] on its own line; a dollar
 * sign is always an ordinary character. Code spans and fenced code are never searched.
 */
export type Formula = { tex: string; display: boolean; /** As written, delimiters included. */ source: string };
export type Segment = string | Formula;

const BLANK_LINE = String.raw`(?!\n[ \t]*\n)`;
const TOKENS = new RegExp(
  [
    // A fenced block, up to its closing fence or the end of the text.
    String.raw`^[ \t>]{0,20}(?:(?:[-*+]|\d{1,9}[.)])[ \t]{1,4})?(?<fence>\x60{3,}|~{3,})[^\n\x60]*(?:[\s\S]*?\n[ \t>]{0,20}\k<fence>[\x60~]*[ \t]*(?=\n|(?![\s\S]))|[\s\S]*(?![\s\S]))`,
    // A code span: the same number of backticks on both sides, within one paragraph.
    String.raw`(?<!\x60)(?<ticks>\x60+)(?!\x60)(?:${BLANK_LINE}[\s\S])*?(?<!\x60)\k<ticks>(?!\x60)`,
    String.raw`\\\((?<inline>(?:${BLANK_LINE}(?:\\[^)]|[^\\]))+)\\\)`,
    String.raw`\\\[(?<display>(?:\\[^\]]|[^\\])+)\\\]`,
    // Any other escape, so the second half of \\( is not read as an opening delimiter.
    String.raw`\\[\s\S]`,
  ].join('|'),
  'gm',
);

/** \[p12\] is a page citation with escaped brackets, not an equation. */
const ESCAPED_CITATION = /^\s*(?:b\d+\s+)?p\d+\s*$/;

export function splitMath(text: string): Segment[] {
  if (!text.includes('\\(') && !text.includes('\\[')) return text ? [text] : [];
  const out: Segment[] = [];
  let from = 0;
  for (const match of text.matchAll(TOKENS)) {
    const { inline, display } = match.groups!;
    const tex = (inline ?? display ?? '').trim();
    if (!tex || (display !== undefined && ESCAPED_CITATION.test(tex))) continue;
    if (match.index > from) out.push(text.slice(from, match.index));
    out.push({ tex, display: display !== undefined, source: match[0] });
    from = match.index + match[0].length;
  }
  if (from < text.length) out.push(text.slice(from));
  return out;
}
