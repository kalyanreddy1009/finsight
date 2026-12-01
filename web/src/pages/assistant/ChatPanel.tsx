import { useEffect, useRef } from "react";
import { Button } from "../../components/Button";
import { ChatComposer } from "./ChatComposer";
import { ChatLog } from "./ChatLog";
import { SuggestionChips } from "./SuggestionChips";
import { ThisMonthCard } from "./ThisMonthCard";
import { useChat } from "./useChat";

interface ChatPanelProps {
  enabled: boolean;
  // True while any AI request runs, including the summary.
  aiBusy: boolean;
  onChatBusyChange: (busy: boolean) => void;
  onSummaryBusyChange: (busy: boolean) => void;
  onAiProblem: () => void;
}

// One conversation column. Chat is only enabled when the local AI is ready. The conversation is never stored.
export function ChatPanel({ enabled, aiBusy, onChatBusyChange, onSummaryBusyChange, onAiProblem }: ChatPanelProps) {
  const chat = useChat(onAiProblem);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const started = chat.entries.length > 0 || chat.pending || chat.failure !== null;

  useEffect(() => {
    onChatBusyChange(chat.pending);
  }, [chat.pending, onChatBusyChange]);

  function retry() {
    chat.retry();
    inputRef.current?.focus();
  }

  function sendSuggestion(question: string) {
    chat.send(question);
    inputRef.current?.focus();
  }

  return (
    <div className="conversation">
      <div className="conversation-body">
        {/* Hidden, not unmounted, once the conversation starts: a written summary is still there after Clear. */}
        <div className="conversation-start" hidden={started}>
          <ThisMonthCard aiReady={enabled} aiBusy={aiBusy} onBusyChange={onSummaryBusyChange} onAiProblem={onAiProblem} />
          <SuggestionChips disabled={!enabled || aiBusy} onPick={sendSuggestion} />
        </div>
        {chat.entries.length > 0 ? (
          <div className="conversation-tools">
            <Button variant="plain" onClick={chat.clear} disabled={aiBusy}>
              Clear conversation
            </Button>
          </div>
        ) : null}
        <ChatLog entries={chat.entries} pending={chat.pending} failure={chat.failure} onRetry={retry} />
      </div>
      <ChatComposer enabled={enabled} aiBusy={aiBusy} inputRef={inputRef} onSend={chat.send} />
    </div>
  );
}
