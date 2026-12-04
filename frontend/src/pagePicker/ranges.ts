/** Page lists as people write them: "1-12, 498-512". Page numbers are the PDF's own, from 1. */

export type ParsedRanges = { pages: number[]; error?: undefined } | { pages?: undefined; error: string };

export function parseRanges(text: string, pageCount: number): ParsedRanges {
  const pages = new Set<number>();
  for (const part of text.split(/[,;\s]*[,;\n][,;\s]*/).map((item) => item.trim())) {
    if (!part) continue;
    const match = part.match(/^(\d+)(?:\s*[-\u2013]\s*(\d+))?$/);
    if (!match) return { error: `"${part}" is not a page or a range like 1-12.` };
    const first = Number(match[1]);
    const last = Number(match[2] ?? match[1]);
    if (first < 1 || last > pageCount) return { error: `"${part}" is outside this PDF's pages, 1-${pageCount}.` };
    if (last < first) return { error: `"${part}" runs backwards.` };
    for (let page = first; page <= last; page++) pages.add(page);
  }
  return { pages: [...pages].sort((a, b) => a - b) };
}

export function formatRanges(pages: Iterable<number>): string {
  const sorted = [...new Set(pages)].sort((a, b) => a - b);
  const parts: string[] = [];
  for (let i = 0; i < sorted.length; ) {
    let end = i;
    while (sorted[end + 1] === sorted[end] + 1) end++;
    parts.push(end === i ? `${sorted[i]}` : `${sorted[i]}-${sorted[end]}`);
    i = end + 1;
  }
  return parts.join(', ');
}
