import { useState } from "react";
import { PageHeader } from "../components/PageHeader";
import { useDocumentTitle } from "../hooks/useDocumentTitle";
import "../styles/assistant.css";
import { ChatPanel } from "./assistant/ChatPanel";
import { PRIVACY_LINE, StatusCard } from "./assistant/StatusCard";
import { StatusPill } from "./assistant/StatusPill";
import { useAiStatus } from "./assistant/useAiStatus";

export function AssistantPage() {
  useDocumentTitle("Assistant");
  const { state, check } = useAiStatus();
  const ready = state.kind === "ready";
  // Chat and the summary can each be in flight. The page is busy while either one is.
  const [chatBusy, setChatBusy] = useState(false);
  const [summaryBusy, setSummaryBusy] = useState(false);
  const aiBusy = chatBusy || summaryBusy;

  return (
    <div className="assistant">
      <PageHeader title="Assistant" meta={PRIVACY_LINE} actions={<StatusPill state={state} />} />
      <div className="assistant-column">
        <StatusCard state={state} onCheck={check} />
        <ChatPanel
          enabled={ready}
          aiBusy={aiBusy}
          onChatBusyChange={setChatBusy}
          onSummaryBusyChange={setSummaryBusy}
          onAiProblem={check}
        />
      </div>
    </div>
  );
}
