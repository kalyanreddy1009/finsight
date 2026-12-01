import { useLayoutEffect, useState, type FormEvent, type KeyboardEvent, type RefObject } from "react";
import { MAX_QUESTION_LENGTH } from "../../api/ai";
import { Button } from "../../components/Button";

const DISABLED_HINT = "Chat turns on when the local AI is ready.";
const ENABLED_HINT = "Enter to send · Shift+Enter for a new line";
const MAX_LINES = 6;

interface ChatComposerProps {
  enabled: boolean;
  // True while any AI request runs (chat or summary). Send stops accepting input.
  aiBusy: boolean;
  inputRef: RefObject<HTMLTextAreaElement>;
  // Returns true when the question was accepted, so the draft can be cleared.
  onSend: (question: string) => boolean;
}

function SendIcon() {
  return (
    <svg
      viewBox="0 0 24 24"
      width="18"
      height="18"
      fill="none"
      stroke="currentColor"
      strokeWidth="2.25"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
    >
      <path d="M12 19V5" />
      <path d="M5 12l7-7 7 7" />
    </svg>
  );
}

// Grows the box with its text, up to six lines; past that it scrolls.
function fitHeight(box: HTMLTextAreaElement | null) {
  if (box === null) {
    return;
  }
  box.style.height = "auto";
  if (box.scrollHeight === 0) {
    return;
  }
  const style = window.getComputedStyle(box);
  const line = Number.parseFloat(style.lineHeight);
  const padding = Number.parseFloat(style.paddingTop) + Number.parseFloat(style.paddingBottom);
  const limit = Number.isFinite(line) && Number.isFinite(padding) ? line * MAX_LINES + padding : box.scrollHeight;
  box.style.height = `${Math.min(box.scrollHeight, limit)}px`;
}

export function ChatComposer({ enabled, aiBusy, inputRef, onSend }: ChatComposerProps) {
  const [draft, setDraft] = useState("");
  const blocked = !enabled || aiBusy;

  useLayoutEffect(() => {
    fitHeight(inputRef.current);
  }, [draft, inputRef]);

  // Keeps keyboard users in place: the control they used may be disabled or removed by the send.
  function focusInput() {
    inputRef.current?.focus();
  }

  function submit() {
    if (!blocked && onSend(draft)) {
      setDraft("");
    }
    focusInput();
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    submit();
  }

  function handleKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      submit();
    }
  }

  return (
    <form className="composer" onSubmit={handleSubmit}>
      <div className="composer-field">
        <label htmlFor="chat-input" className="visually-hidden">
          Your question
        </label>
        <textarea
          id="chat-input"
          ref={inputRef}
          className="composer-input"
          rows={1}
          placeholder="Ask about your money"
          maxLength={MAX_QUESTION_LENGTH}
          value={draft}
          disabled={!enabled}
          aria-describedby="chat-input-hint"
          onChange={(event) => setDraft(event.target.value)}
          onKeyDown={handleKeyDown}
        />
        <Button type="submit" variant="primary" className="composer-send" aria-label="Send" disabled={blocked || draft.trim() === ""}>
          <SendIcon />
        </Button>
      </div>
      <p id="chat-input-hint" className="caption is-quiet composer-hint">
        {enabled ? ENABLED_HINT : DISABLED_HINT}
      </p>
    </form>
  );
}
