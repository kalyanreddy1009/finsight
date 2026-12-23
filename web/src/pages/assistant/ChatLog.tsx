import { useEffect, useRef } from "react";
import { Button } from "../../components/Button";
import { sourcesLine } from "./toolLabels";
import type { ChatFailure, ChatEntry } from "./useChat";

interface ChatLogProps {
  entries: readonly ChatEntry[];
  pending: boolean;
  failure: ChatFailure | null;
  onRetry: () => void;
}

function prefersReducedMotion(): boolean {
  return typeof window.matchMedia === "function" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

// Message text is a plain React text node (pre-wrap in CSS): model output is never parsed as HTML.
export function ChatLog({ entries, pending, failure, onRetry }: ChatLogProps) {
  const end = useRef<HTMLDivElement>(null);
  const active = entries.length > 0 || pending || failure !== null;
  const lastIsAssistant = entries[entries.length - 1]?.role === "assistant";

  // Keeps the newest message in view; smooth only when the person has not asked for less motion.
  useEffect(() => {
    if (active) {
      end.current?.scrollIntoView?.({ block: "end", behavior: prefersReducedMotion() ? "auto" : "smooth" });
    }
  }, [active, entries.length, pending, failure]);

  return (
    <div className="chat-log" role="log" aria-live="polite" aria-label="Conversation">
      {entries.map((entry, index) => {
        const startsRun = entry.role === "assistant" && entries[index - 1]?.role !== "assistant";
        return (
          <div key={entry.id} className={`chat-msg chat-msg-${entry.role}`}>
            {entry.role === "user" ? <span className="visually-hidden">You</span> : null}
            {startsRun ? <span className="caption chat-who">FinSight</span> : null}
            <p className="chat-text">{entry.text}</p>
            {entry.toolsUsed ? <p className="caption chat-sources">{sourcesLine(entry.toolsUsed)}</p> : null}
          </div>
        );
      })}
      {pending ? (
        <div className="chat-msg chat-msg-assistant chat-typing">
          {lastIsAssistant ? null : <span className="caption chat-who">FinSight</span>}
          <span className="typing-dots" aria-hidden="true">
            <span />
            <span />
            <span />
          </span>
          <span className="typing-label">Thinking…</span>
          <span className="caption is-quiet typing-note">This can take up to two minutes.</span>
        </div>
      ) : null}
      {failure !== null ? (
        <div className="chat-error">
          <p className="caption chat-error-text">{failure.message}</p>
          <Button variant="plain" onClick={onRetry}>
            Try again
          </Button>
        </div>
      ) : null}
      <div ref={end} className="chat-end" aria-hidden="true" />
    </div>
  );
}
