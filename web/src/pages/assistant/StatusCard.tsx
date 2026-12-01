import { useState } from "react";
import { Button } from "../../components/Button";
import type { AiState } from "./useAiStatus";

export const PRIVACY_LINE = "Private: runs on this device and only reads your numbers.";

interface StatusCardProps {
  state: AiState;
  onCheck: () => void;
}

// Guidance for getting the local AI running. Nothing shows while it is checking or ready: the header pill says so.
export function StatusCard({ state, onCheck }: StatusCardProps) {
  if (state.kind === "loading" || state.kind === "ready") {
    return null;
  }
  return (
    <section className="panel ai-notice" aria-labelledby="ai-status-heading">
      <StatusBody state={state} onCheck={onCheck} />
    </section>
  );
}

function StatusBody({ state, onCheck }: StatusCardProps) {
  switch (state.kind) {
    case "missing":
      return (
        <>
          <h2 id="ai-status-heading" className="section-title">
            Install the assistant model
          </h2>
          <p>
            Ollama is running, but <span className="num">{state.model}</span> is not installed. Run this command in a terminal.
          </p>
          <CopyCommand command={`ollama pull ${state.model}`} />
          <Button className="ai-check-again" onClick={onCheck}>
            Check again
          </Button>
        </>
      );
    case "down":
      return (
        <>
          <h2 id="ai-status-heading" className="section-title">
            The local AI is not running
          </h2>
          <ol className="ai-steps">
            <li>
              Install Ollama from <span className="num">ollama.com</span>.
            </li>
            <li>
              {state.model === null ? (
                "Then pull the AI model with ollama pull followed by the model name."
              ) : (
                <>
                  Then run <code className="ai-command">{`ollama pull ${state.model}`}</code>.
                </>
              )}
            </li>
          </ol>
          <Button className="ai-check-again" onClick={onCheck}>
            Check again
          </Button>
        </>
      );
    case "error":
      return (
        <>
          <h2 id="ai-status-heading" className="section-title">
            The assistant is unavailable
          </h2>
          <p>{state.message}</p>
          <Button className="ai-check-again" onClick={onCheck}>
            Check again
          </Button>
        </>
      );
    default:
      return null;
  }
}

// Shows the command in monospace with a button that copies it. Copying is a convenience only.
function CopyCommand({ command }: { command: string }) {
  const [copied, setCopied] = useState<"idle" | "done" | "failed">("idle");

  async function copy() {
    // Clear the last result first, so a repeat copy or failure is announced again.
    setCopied("idle");
    try {
      await navigator.clipboard.writeText(command);
      setCopied("done");
    } catch {
      setCopied("failed");
    }
  }

  return (
    <div className="ai-copy">
      <code className="ai-command">{command}</code>
      <Button variant="secondary" onClick={() => void copy()}>
        {copied === "done" ? "Copied" : "Copy command"}
      </Button>
      <p className="visually-hidden" role="status">
        {copied === "done" ? "Command copied." : ""}
      </p>
      {copied === "failed" ? (
        <p className="caption ai-copy-error" role="alert">
          Could not copy. Select the command and copy it by hand.
        </p>
      ) : null}
    </div>
  );
}
