export function isCorrectChoice(choice: string, correctChoice: string): boolean {
  return String(choice).trim() === String(correctChoice).trim();
}
