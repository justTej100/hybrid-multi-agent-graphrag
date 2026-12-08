/** Text from a PDF breaks where the printed line ended. Join those lines, but keep lists and formulas on their own lines. */
const LIST_ITEM = /^([\u2022\u2013*-]\s|\(?([a-z]|[ivx]{1,4}|\d{1,2})[.)]\s)/i;

export function flow(text: string): string {
  let result = '';
  let previous = '';
  for (const line of text.split('\n').map((part) => part.trim()).filter(Boolean)) {
    // A short line that ends a sentence ends a paragraph. A very short one is often part of a formula.
    const newLine = !previous || LIST_ITEM.test(line) || previous.length < 12 || (previous.length < 45 && /[.!?:]$/.test(previous));
    if (!result) result = line;
    else if (newLine) result += `\n${line}`;
    else if (/[a-z]\u2010$/.test(result) && /^[a-z]/.test(line)) result = result.slice(0, -1) + line;
    else result += ` ${line}`;
    previous = line;
  }
  return result;
}
