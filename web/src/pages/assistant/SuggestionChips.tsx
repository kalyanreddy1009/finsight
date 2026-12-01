export const SUGGESTED_QUESTIONS: readonly string[] = [
  "How much can I safely spend this week?",
  "Where did most of my money go this month?",
  "Which bills are due soon?",
  "Am I on track with my goals?",
];

interface SuggestionChipsProps {
  disabled: boolean;
  onPick: (question: string) => void;
}

export function SuggestionChips({ disabled, onPick }: SuggestionChipsProps) {
  return (
    <div className="assistant-chips" role="group" aria-label="Suggested questions">
      {SUGGESTED_QUESTIONS.map((question) => (
        <button key={question} type="button" className="chip" disabled={disabled} onClick={() => onPick(question)}>
          {question}
        </button>
      ))}
    </div>
  );
}
