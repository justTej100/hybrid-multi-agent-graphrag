import type { StudySessionSummary } from '../../api';

export function sessionToResume(sessions: StudySessionSummary[], documentId: string | null): StudySessionSummary | undefined {
  if (!documentId) return sessions[0];
  return sessions.find(({ scope }) => scope?.type === 'document' && scope.document_id === documentId);
}
