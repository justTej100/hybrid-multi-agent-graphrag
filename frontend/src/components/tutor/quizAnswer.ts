/**
 * Whether a choice is the right answer. The backend names the answer by its text and ignores
 * spaces around it when it checks a quiz (_quiz_problems in backend/agents/EvalAgent.py).
 */
export function isCorrectChoice(choice: string, correctChoice: string): boolean {
  return String(choice).trim() === String(correctChoice).trim();
}
