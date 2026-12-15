/**
 * Stands in for rich/figureUrl in the demo: the sample books have no pages to crop,
 * so each sample figure is a small drawing made here.
 */
const page = (width: number, height: number, body: string) =>
  `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${width} ${height}" width="${width}" height="${height}" font-family="Georgia, serif" font-size="13" fill="#1f2328"><rect width="100%" height="100%" fill="#ffffff"/>${body}</svg>`;

const DRAWINGS: Record<string, string> = {
  'light-curve': page(
    360,
    220,
    '<path d="M50 20V180H340" fill="none" stroke="#1f2328" stroke-width="1.5"/>' +
      '<path d="M50 180C90 80 140 50 330 44" fill="none" stroke="#1f2328" stroke-width="2.5"/>' +
      '<path d="M50 38H340" stroke="#8a8a82" stroke-dasharray="5 4"/>' +
      '<text x="150" y="205">Light level</text><text x="20" y="130" transform="rotate(-90 26 130)">Sugar made</text><text x="262" y="32">maximum</text>',
  ),
  'leaf-table': page(
    360,
    130,
    '<path d="M20 45H340M20 20H340M20 115H340" stroke="#1f2328"/>' +
      '<text x="30" y="37">Leaf</text><text x="150" y="37">Maximum</text><text x="260" y="37">Half-light</text>' +
      '<text x="30" y="70">Sun</text><text x="150" y="70">24</text><text x="260" y="70">300</text>' +
      '<text x="30" y="100">Shade</text><text x="150" y="100">9</text><text x="260" y="100">80</text>',
  ),
  'loss-equation': page(
    300,
    70,
    '<g font-size="20" font-style="italic"><text x="60" y="43">N = S − r · t</text></g><text x="255" y="42">(4.2)</text>',
  ),
};

export function figureUrl(_documentId: string, figureId: string): string {
  return `data:image/svg+xml,${encodeURIComponent(DRAWINGS[figureId] ?? '')}`;
}
