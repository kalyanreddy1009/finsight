import { useState } from "react";
import { PageHeader } from "../components/PageHeader";
import { useDocumentTitle } from "../hooks/useDocumentTitle";
import "../styles/assistant.css";
import { ChatPanel } from "./assistant/ChatPanel";
import { CloudReviewCard } from "./assistant/CloudReviewCard";
import { PRIVACY_LINE, StatusCard } from "./assistant/StatusCard";
import { StatusPill } from "./assistant/StatusPill";
import { useAiStatus } from "./assistant/useAiStatus";
import { useCloudStatus } from "./assistant/useCloudStatus";

// Used instead of PRIVACY_LINE when the server allows a cloud review, so the line stays true.
const CLOUD_PRIVACY_LINE = "Chat stays on this device. A cloud review sends only what you approve.";

export function AssistantPage() {
  useDocumentTitle("Assistant");
  const { state, check } = useAiStatus();
  const ready = state.kind === "ready";
  // Chat and the summary can each be in flight. The page is busy while either one is.
  const [chatBusy, setChatBusy] = useState(false);
  const [summaryBusy, setSummaryBusy] = useState(false);
  const [cloudBusy, setCloudBusy] = useState(false);
  const aiBusy = chatBusy || summaryBusy || cloudBusy;
  const cloud = useCloudStatus();

  return (
    <div className="assistant">
      <PageHeader
        title="Assistant"
        meta={cloud === null ? PRIVACY_LINE : CLOUD_PRIVACY_LINE}
        actions={<StatusPill state={state} />}
      />
      <div className="assistant-column">
        <StatusCard state={state} onCheck={check} />
        {cloud === null ? null : <CloudReviewCard status={cloud} aiBusy={aiBusy} onBusyChange={setCloudBusy} />}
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
