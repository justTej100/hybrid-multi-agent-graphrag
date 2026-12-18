// Maths, tables and figures in answers. Every sentence, equation and book here is made up.
import assert from 'node:assert/strict';
import { after, before, test } from 'node:test';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { createServer } from 'vite';
import { splitMath } from '../../frontend/src/rich/splitMath.ts';

let vite;
let RichText, MathText, FigureList, AnswerBlock, pickFigures, renderTex;

before(async () => {
  vite = await createServer({ server: { middlewareMode: true, ws: false, watch: null }, appType: 'custom', optimizeDeps: { noDiscovery: true }, logLevel: 'error' });
  const load = async (path) => vite.ssrLoadModule(path);
  RichText = (await load('/src/rich/RichText.tsx')).default;
  MathText = (await load('/src/rich/MathText.tsx')).default;
  FigureList = (await load('/src/rich/FigureList.tsx')).default;
  AnswerBlock = (await load('/src/components/AnswerBlock.tsx')).default;
  ({ pickFigures } = await load('/src/rich/pickFigures.ts'));
});
after(() => vite.close());

const html = (component, props) => renderToStaticMarkup(createElement(component, props));
const rich = (text) => html(RichText, { text });
const maths = (text) => splitMath(text).filter((part) => typeof part !== 'string');

test('before KaTeX arrives, the source is shown', async () => {
  assert.match(rich('So \\(a_1\\) grows'), /math-source">\\\(a_1\\\)</);
  await (await vite.ssrLoadModule('/src/rich/FormulaView.tsx')).loadKatex();
  ({ renderTex } = await vite.ssrLoadModule('/src/rich/katexRender.ts'));
  assert.match(rich('So \\(a_1\\) grows'), /class="katex"/);
});

test('inline and display maths are found', () => {
  assert.deepEqual(maths('Let \\(x\\) be\n\\[ y = 2x \\]'), [
    { tex: 'x', display: false, source: '\\(x\\)' },
    { tex: 'y = 2x', display: true, source: '\\[ y = 2x \\]' },
  ]);
  // A line break with spacing inside an equation is not the closing delimiter.
  assert.equal(maths('\\[ a \\\\[2pt] b \\]')[0].tex, 'a \\\\[2pt] b');
  assert.equal(maths('\\[\na\n\nb\n\\]').length, 1);
});

test('dollar signs are ordinary text', () => {
  const text = 'Seeds cost $5 and pots cost $12, or $x$ in all.';
  assert.deepEqual(splitMath(text), [text]);
  assert.equal(rich(text), `<p>${text}</p>`);
});

test('unclosed, empty and escaped delimiters are not maths', () => {
  for (const text of ['open \\(x + 1', 'open \\[x', '\\( \\)', 'a \\\\(b\\\\) c', 'one \\(a\n\nnew paragraph b\\)', 'see \\[p12\\] and \\[b1 p12\\]']) {
    assert.deepEqual(maths(text), [], text);
  }
  assert.match(rich('open \\(x + 1'), /x \+ 1/);
});

test('citations work next to maths', () => {
  const out = rich('Growth is \\(g\\)[p12], then \\(h\\) [b1 p12](and more). [p12]\\(k\\)');
  assert.equal(out.match(/class="katex"/g).length, 3);
  assert.match(out, /\[p12\], then/);
  const source = { source_type: 'chunk', document_id: 'd1', book_label: 'b1', page_number: 12, text: 'x' };
  const answer = html(AnswerBlock, { text: 'So \\(g_1[2]\\)[p12] and \\(h\\) [b1 p12]', sources: [source], onOpenPage() {} });
  assert.match(answer, /cite-chip[^>]*>p12</);
  assert.match(answer, /cite-chip[^>]*>b1 · p12</);
});

test('code is left alone', () => {
  assert.equal(rich('Type `\\(x\\)` here'), '<p>Type <code>\\(x\\)</code> here</p>');
  assert.equal(rich('``a ` \\(x\\)``'), '<p><code>a ` \\(x\\)</code></p>');
  for (const text of ['```\n\\(x\\)\n```', '~~~\n\\[x\\]\n~~~', '```tex\n\\(x\\)', '    \\(x\\)', '- ```\n  \\(x\\)\n  ```']) {
    const out = rich(text);
    assert.doesNotMatch(out, /katex|\uE000/, text);
    assert.match(out, /<code[^>]*>\\[([]x\\[)\]]/, text);
  }
  assert.match(rich('```\ncode\n```\nthen \\(x\\)'), /<\/pre>[\s\S]*class="katex"/);
});

test('LaTeX that cannot be read shows its source', () => {
  for (const tex of ['\\frac{1', '\\nosuchcommand{x}', 'x^2^3', '\\href{javascript:alert(1)}{x}', '\\includegraphics{a.png}', '\\htmlClass{a}{x}']) {
    const out = rich(`A \\(${tex}\\) b`);
    assert.match(out, /math-source/, tex);
    assert.doesNotMatch(out, /katex|<a |<img|#fe0c0d/, tex);
  }
});

test('macros and sizes are limited', () => {
  assert.equal(renderTex('\\def\\a{\\a\\a}\\a', false), null);
  assert.equal(renderTex('x'.repeat(5000), false), null);
  assert.doesNotMatch(renderTex('\\rule{900em}{900em}', false), /900em;/);
  // One formula cannot change the next.
  renderTex('\\gdef\\leaf{x}\\leaf', false);
  assert.equal(renderTex('\\leaf', false), null);
});

test('text can never become HTML', () => {
  const nasty = '<img src=x onerror=alert(1)>';
  const table = `| a | b |\n|---|---|\n| ${nasty} | \\(\\text{${nasty}}\\) |`;
  for (const text of [nasty, `\\(\\text{${nasty}}\\)`, `\\(\\frac{${nasty}\\)`, table, `<div>\\(${nasty}\\)</div>`]) {
    for (const out of [rich(text), html(MathText, { text })]) assert.doesNotMatch(out, /<img|<div>\\/, text);
  }
  assert.doesNotMatch(rich('| [a](javascript:alert(1)) | b |\n|---|---|\n| c | d |'), /javascript:/);
  // Someone else's marks do not stand for a formula.
  assert.doesNotMatch(rich('\uE0000\uE001 &#xE000;7&#xE001; `&#xE000;7&#xE001;` \\(x\\)'), /undefined/);
});

test('screen readers get MathML', () => {
  const out = rich('\\[ \\frac{a}{b} \\]');
  assert.match(out, /<math[^>]*display="block"/);
  assert.match(out, /<mfrac>/);
  assert.match(out, /katex-html" aria-hidden="true"/);
  assert.match(out, /class="math-display"/);
});

test('pipe tables become tables', () => {
  const out = rich('Yields:\n| Bed | Mass \\(m\\) |\n|:--|--:|\n| **A** | \\(|x|\\) [p3] |\n| B \\| C | - 5 |\n| D |\n\nAfter');
  assert.match(out, /^<p>Yields:<\/p>/);
  assert.match(out, /<div class="table-scroll"><table><thead><tr><th[^>]*>Bed<\/th>/);
  assert.match(out, /text-align:\s?right/);
  assert.match(out, /<strong>A<\/strong>/);
  assert.match(out, /B \| C<\/td><td[^>]*>- 5</);
  assert.match(out, /<td[^>]*>D<\/td><td[^>]*><\/td>/);
  assert.equal(out.match(/class="katex"/g).length, 2);
  assert.match(out, /<p>After<\/p>$/);
  assert.match(rich('> | a | b |\n> |---|---|\n> | c | d |'), /<blockquote>\s*<div class="table-scroll"/);
  assert.doesNotMatch(rich('this | that\nand | more'), /<table/);
  assert.doesNotMatch(rich('```\n| a | b |\n|---|---|\n```'), /<table/);
});

test('plain text keeps display equations in the line when asked', () => {
  assert.match(html(MathText, { text: 'a \\[x\\] *b*', inline: true }), /^a <span class="math-inline">.*<\/span> \*b\*$/s);
});

const figure = (id, page, extra = {}) => ({ id, kind: 'figure', caption: `Plot ${id}`, page_number: page, document_id: 'd1', width: 40, height: 30, ...extra });

test('figures have alt text, lazy loading and a page button', () => {
  const out = html(FigureList, { figures: [figure('a/b', 4, { caption: 'Plot of \\(x\\)' }), figure('c', 5, { kind: 'equation', caption: null })], onOpenPage() {} });
  assert.match(out, /src="\/documents\/d1\/figures\/a%2Fb" alt="Plot of x"[^>]*loading="lazy"/);
  assert.match(out, /alt="Equation from page 5"/);
  assert.match(out, /Open page 4/);
  assert.equal(html(FigureList, { figures: [] }), '');
  assert.equal(html(FigureList, {}), '');
});

test('figures on cited pages come first, once each', () => {
  const source = (label, page, figures) => ({ source_type: 'chunk', document_id: 'd1', book_label: label, page_number: page, text: '', figures });
  const sources = [source('b1', 4, [figure('a', 4)]), source('b1', 4, [figure('a', 4)]), source('b2', 4, [figure('b', 4)]), source('b1', 9)];
  const ids = (citations) => pickFigures(sources, citations).map((item) => item.id);
  assert.deepEqual(ids([{ label: 'b2', page: 4 }]), ['b']);
  assert.deepEqual(ids([{ label: null, page: 4 }]), ['a', 'b']);
  assert.deepEqual(ids([{ label: 'b1', page: 9 }]), ['a', 'b']);
  assert.deepEqual(pickFigures([source('b1', 1, null)], []), []);
});
