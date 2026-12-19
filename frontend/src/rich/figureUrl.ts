export function figureUrl(documentId: string, figureId: string): string {
  return `/documents/${encodeURIComponent(documentId)}/figures/${encodeURIComponent(figureId)}`;
}
