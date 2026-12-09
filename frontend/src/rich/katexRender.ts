/** KaTeX, its styles and its fonts. Only ever imported on demand, by FormulaView. */
import katex from 'katex';
import 'katex/dist/katex.min.css';

const MAX_LENGTH = 4000;
/** KaTeX marks a command it refuses (such as \href with trust off) in this colour instead of throwing. */
const REFUSED = '#fe0c0d';

/** HTML plus MathML for one formula, or null when it should be shown as written. */
export function renderTex(tex: string, display: boolean): string | null {
  if (tex.length > MAX_LENGTH) return null;
  try {
    const html = katex.renderToString(tex, {
      displayMode: display,
      output: 'htmlAndMathml',
      throwOnError: true,
      errorColor: REFUSED,
      trust: false,
      strict: 'ignore',
      maxExpand: 500,
      maxSize: 20,
    });
    return html.includes(REFUSED) ? null : html;
  } catch {
    return null;
  }
}
