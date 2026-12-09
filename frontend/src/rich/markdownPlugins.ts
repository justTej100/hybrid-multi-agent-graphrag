/**
 * Two additions to Markdown, as one remark plugin: maths, and pipe tables.
 * Both only build syntax-tree nodes, so nothing in the text can become raw HTML.
 */
import { splitMath, type Formula } from './splitMath';

type Node = {
  type: string;
  value?: string;
  children?: Node[];
  position?: { start: { offset?: number }; end: { offset?: number } };
  [key: string]: unknown;
};
type Parser = { parse(text: string): unknown };

// Private-use characters around the formula's number. Markdown treats them as letters.
const MARK = /\uE000(\d+)\uE001/g;

/** Swap each formula for a mark, so Markdown does not read its backslashes, underscores and pipes. */
export function hideMath(text: string): { markdown: string; formulas: Formula[] } {
  const formulas: Formula[] = [];
  const markdown = splitMath(text.replace(/[\uE000\uE001]/g, ''))
    .map((segment) => (typeof segment === 'string' ? segment : `\uE000${formulas.push(segment) - 1}\uE001`))
    .join('');
  return { markdown, formulas };
}

function placeFormulas(node: Node, formulas: Formula[]) {
  const restore = (value: string) => value.replace(MARK, (_, n) => formulas[Number(n)]?.source ?? '');
  // Code, raw HTML (shown as text) and link addresses get the original characters back.
  for (const [key, value] of Object.entries(node)) {
    if (key !== 'type' && typeof value === 'string') node[key] = restore(value);
  }
  node.children = node.children?.flatMap((child) => {
    if (child.type !== 'text') {
      placeFormulas(child, formulas);
      return [child];
    }
    return child.value!.split(MARK).flatMap((part, index): Node[] => {
      // split() puts the captured numbers at the odd positions.
      if (index % 2) return [{ type: 'formula', data: { hName: 'span', hProperties: { dataFormula: part } } }];
      return part ? [{ type: 'text', value: part }] : [];
    });
  });
}

const DELIMITER_ROW = /^\|?[ \t]*:?-+:?[ \t]*(?:\|[ \t]*:?-+:?[ \t]*)*\|?$/;

function cells(row: string): string[] {
  const inner = row.trim().replace(/^\|/, '').replace(/(?<!\\)\|$/, '');
  return inner.split(/(?<!\\)\|/).map((cell) => cell.replace(/\\\|/g, '|').trim());
}

function tableIn(source: string, parser: Parser): Node[] | null {
  const lines = source.split(/\r?\n/).map((line, index) => (index ? line.replace(/^[ \t>]+/, '') : line).trimEnd());
  const at = lines.findIndex(
    (line, index) =>
      index > 0 &&
      line.includes('|') &&
      lines[index - 1].includes('|') &&
      DELIMITER_ROW.test(line) &&
      cells(line).length === cells(lines[index - 1]).length,
  );
  if (at < 0) return null;

  const blocks = (text: string) => (parser.parse(text) as Node).children ?? [];
  const align = cells(lines[at]).map((cell) => {
    const [left, right] = [cell.startsWith(':'), cell.endsWith(':')];
    return left && right ? 'center' : right ? 'right' : left ? 'left' : null;
  });
  const row = (line: string): Node => {
    const found = cells(line);
    return {
      type: 'tableRow',
      children: align.map((_, index) => {
        const text = found[index] ?? '';
        const parsed = blocks(text);
        // "- 5" in a cell is text, not a list.
        const inline = parsed.length === 1 && parsed[0].type === 'paragraph';
        return { type: 'tableCell', children: inline ? parsed[0].children : [{ type: 'text', value: text }] };
      }),
    };
  };
  const rows = [lines[at - 1], ...lines.slice(at + 1)].map(row);
  return [...blocks(lines.slice(0, at - 1).join('\n')), { type: 'table', align, children: rows }];
}

function placeTables(node: Node, markdown: string, parser: Parser) {
  node.children = node.children?.flatMap((child) => {
    if (child.type === 'paragraph') {
      const { start, end } = child.position ?? {};
      return tableIn(markdown.slice(start?.offset, end?.offset), parser) ?? [child];
    }
    placeTables(child, markdown, parser);
    return [child];
  });
}

export function mathAndTables(this: unknown, { formulas }: { formulas: Formula[] }) {
  const parser = this as Parser;
  return (tree: unknown, file: unknown) => {
    placeTables(tree as Node, String(file), parser);
    placeFormulas(tree as Node, formulas);
  };
}
