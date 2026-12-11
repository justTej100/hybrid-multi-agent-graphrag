import type { StudySessionSummary } from '../../api';

/** The saved session to go on with: the latest one, or with a book chosen the latest one about that book. */
export function sessionToResume(sessions: StudySessionSummary[], documentId: string | null): StudySessionSummary | undefined {
  if (!documentId) return sessions[0];
  return sessions.find(({ scope }) => scope?.type === 'document' && scope.document_id === documentId);
}
