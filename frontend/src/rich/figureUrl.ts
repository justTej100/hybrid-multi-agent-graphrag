/** Where a figure's image is served. The UI demo swaps this file for drawings of its own. */
export function figureUrl(documentId: string, figureId: string): string {
  return `/documents/${encodeURIComponent(documentId)}/figures/${encodeURIComponent(figureId)}`;
}
