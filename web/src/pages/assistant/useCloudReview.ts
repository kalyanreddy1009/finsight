import { useEffect, useRef, useState } from "react";
import { analyzeWithCloud, previewCloudPayload } from "../../api/ai";
import { ApiError } from "../../api/client";
import type { CloudPreview, CloudReviewReply } from "../../api/types";

export type SendState =
  | { kind: "idle" }
  | { kind: "sending" }
  // The reply was lost on the network: the owner may send the same request again, with the same key.
  | { kind: "lost"; message: string }
  // The server was busy and sent nothing on, so the approval still stands.
  | { kind: "waiting"; message: string }
  // The server answered with an error: this approval is spent and a new preview is needed.
  | { kind: "stale"; message: string };

export type ReviewState =
  | { phase: "closed" }
  | { phase: "loading" }
  | { phase: "failed"; message: string }
  // key is the idempotency key, one per preview.
  | { phase: "ready"; preview: CloudPreview; key: string; send: SendState };

const PREVIEW_FALLBACK = "Could not prepare the preview. Try again.";
const SEND_FALLBACK = "The cloud review did not finish. Review again to retry.";
// Answers given before the server looks at the approval.
const UNTOUCHED_CODES: ReadonlySet<string> = new Set(["AI_BUSY", "RATE_LIMITED"]);
const MAX_TIMER_MS = 2_147_483_647;

function messageFrom(error: unknown, fallback: string): string {
  return error instanceof ApiError ? error.message : fallback;
}

function failedSend(error: unknown): SendState {
  const message = messageFrom(error, SEND_FALLBACK);
  if (error instanceof ApiError && error.code === "NETWORK_ERROR") {
    return { kind: "lost", message };
  }
  return { kind: error instanceof ApiError && UNTOUCHED_CODES.has(error.code) ? "waiting" : "stale", message };
}

// An unreadable expiry counts as expired.
function isPast(expiresAt: string): boolean {
  return !(Date.now() < Date.parse(expiresAt));
}

// Preview, approve and send. Nothing leaves this computer except through send(), which only the send button calls.
// Nothing is remembered: closing drops the preview, and there is no stored consent.
export function useCloudReview(onBusyChange: (busy: boolean) => void) {
  const [review, setReview] = useState<ReviewState>({ phase: "closed" });
  const [result, setResult] = useState<CloudReviewReply | null>(null);
  const [expiredKey, setExpiredKey] = useState<string | null>(null);
  // Grows each time the card opens the dialog, so a dialog the browser closed by itself can be shown again.
  const [opening, setOpening] = useState(0);
  const mounted = useRef(true);
  const sendingRef = useRef(false);
  // Drops a preview that arrives after its dialog was closed or replaced.
  const previewRequest = useRef(0);

  const sending = review.phase === "ready" && review.send.kind === "sending";
  const previewKey = review.phase === "ready" ? review.key : null;
  const expiresAt = review.phase === "ready" ? review.preview.expires_at : null;

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  useEffect(() => {
    onBusyChange(sending);
  }, [sending, onBusyChange]);

  // If the card unmounts mid-request, the parent must not stay locked.
  useEffect(() => () => onBusyChange(false), [onBusyChange]);

  // Escape must not close the dialog mid-send. Some browsers ignore a prevented cancel event, so stop the key itself.
  useEffect(() => {
    if (!sending) {
      return;
    }
    const keepOpen = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
      }
    };
    document.addEventListener("keydown", keepOpen, true);
    return () => document.removeEventListener("keydown", keepOpen, true);
  }, [sending]);

  useEffect(() => {
    if (previewKey === null || expiresAt === null) {
      return;
    }
    const remaining = Date.parse(expiresAt) - Date.now();
    const delay = Number.isNaN(remaining) ? 0 : Math.min(Math.max(remaining, 0), MAX_TIMER_MS);
    const timer = setTimeout(() => setExpiredKey(previewKey), delay);
    return () => clearTimeout(timer);
  }, [previewKey, expiresAt]);

  async function loadPreview() {
    previewRequest.current += 1;
    const current = previewRequest.current;
    setReview({ phase: "loading" });
    try {
      const preview = await previewCloudPayload();
      if (mounted.current && current === previewRequest.current) {
        setReview({ phase: "ready", preview, key: crypto.randomUUID(), send: { kind: "idle" } });
      }
    } catch (error) {
      if (mounted.current && current === previewRequest.current) {
        setReview({ phase: "failed", message: messageFrom(error, PREVIEW_FALLBACK) });
      }
    }
  }

  function open() {
    if (sendingRef.current) {
      return;
    }
    setOpening((count) => count + 1);
    void loadPreview();
  }

  function close() {
    if (sendingRef.current) {
      return;
    }
    previewRequest.current += 1;
    setReview({ phase: "closed" });
  }

  async function send() {
    if (sendingRef.current || review.phase !== "ready" || review.send.kind === "stale") {
      return;
    }
    const { preview, key } = review;
    if (isPast(preview.expires_at)) {
      setExpiredKey(key);
      return;
    }
    sendingRef.current = true;
    setReview({ phase: "ready", preview, key, send: { kind: "sending" } });
    try {
      const reply = await analyzeWithCloud(preview, key);
      if (mounted.current) {
        setResult(reply);
        setReview({ phase: "closed" });
      }
    } catch (error) {
      if (mounted.current) {
        setReview({ phase: "ready", preview, key, send: failedSend(error) });
      }
    } finally {
      sendingRef.current = false;
    }
  }

  return {
    review,
    result,
    opening,
    sending,
    expired: previewKey !== null && previewKey === expiredKey,
    open,
    close,
    send: () => void send(),
    reviewAgain: () => void loadPreview(),
  };
}

export type CloudReviewFlow = ReturnType<typeof useCloudReview>;
