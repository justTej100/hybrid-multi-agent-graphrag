export type Formula = { tex: string; display: boolean; source: string };
export type Segment = string | Formula;

const BLANK_LINE = String.raw`(?!\n[ \t]*\n)`;
const TOKENS = new RegExp(
  [
    String.raw`^[ \t>]{0,20}(?:(?:[-*+]|\d{1,9}[.)])[ \t]{1,4})?(?<fence>\x60{3,}|~{3,})[^\n\x60]*(?:[\s\S]*?\n[ \t>]{0,20}\k<fence>[\x60~]*[ \t]*(?=\n|(?![\s\S]))|[\s\S]*(?![\s\S]))`,
    String.raw`(?<!\x60)(?<ticks>\x60+)(?!\x60)(?:${BLANK_LINE}[\s\S])*?(?<!\x60)\k<ticks>(?!\x60)`,
    String.raw`\\\((?<inline>(?:${BLANK_LINE}(?:\\[^)]|[^\\]))+)\\\)`,
    String.raw`\\\[(?<display>(?:\\[^\]]|[^\\])+)\\\]`,
    String.raw`\\[\s\S]`,
  ].join('|'),
  'gm',
);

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
