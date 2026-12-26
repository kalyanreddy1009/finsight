import { useEffect, useRef, useState } from "react";
import { ApiError } from "../../api/client";
import { getBackupStatus, startBackup, type BackupStatus } from "../../api/backups";
import { Button } from "../../components/Button";
import { LoadError } from "../../components/LoadError";
import { useLoader } from "../../hooks/useLoader";
import { messageFor } from "../accounts/format";
import { finishedText, keepText, lastBackupText, problemTexts } from "./backupText";

const POLL_INTERVAL_MS = 2000;
const MAX_FAILED_POLLS = 5;
const BUSY_LABEL = "Backing up…";
const POLL_GAVE_UP = "Could not check the backup. Reload the page to see how it went.";
const LOCKED_TEXT = "Backups are locked. Only your key file opens them, so keep it away from this computer.";
const MANUAL_COPY_TEXT =
  "Until then, make your own. Stop FinSight first, then copy the database file, any file beside it whose name ends " +
  "in -wal, the folder of statement files and the master key. Without the master key, the statement files cannot be " +
  "opened.";
const OFF_TEXT =
  "To turn them on, choose a backup folder and create a key on the computer that runs FinSight. The README explains " +
  "how.";
const CONFLICT = 409;
const BACKUPS_OFF = "BACKUPS_OFF";
const BACKUP_IN_PROGRESS = "BACKUP_IN_PROGRESS";

function BackupSkeleton() {
  return (
    <div className="panel" aria-busy="true">
      <p className="visually-hidden">Loading backups…</p>
      <div className="skeleton skeleton-line" aria-hidden="true" />
      <div className="skeleton skeleton-line" aria-hidden="true" />
    </div>
  );
}

function OffPanel({ status }: { status: BackupStatus }) {
  const last = lastBackupText(status);
  return (
    <div className="panel">
      <p>Backups are off.</p>
      {status.last_error === null ? null : <p className="caption privacy-problem">{status.last_error.message}</p>}
      <p>{OFF_TEXT}</p>
      {last === null ? null : <p className="caption is-quiet">{`Last backup: ${last}`}</p>}
      <p>{MANUAL_COPY_TEXT}</p>
    </div>
  );
}

interface OnPanelProps {
  status: BackupStatus;
  busy: boolean;
  onBackUp: () => void;
}

function OnPanel({ status, busy, onBackUp }: OnPanelProps) {
  const last = lastBackupText(status);
  return (
    <div className="panel">
      <div className="privacy-row">
        <div className="privacy-row-text">
          <p className="row-title">Last backup</p>
          <p className="caption">{last ?? "None yet"}</p>
        </div>
        <Button
          variant="secondary"
          className="privacy-row-action"
          aria-disabled={busy || undefined}
          onClick={onBackUp}
        >
          {busy ? BUSY_LABEL : "Back up now"}
        </Button>
      </div>
      {problemTexts(status).map((problem) => (
        <p key={problem} className="caption privacy-problem">
          {problem}
        </p>
      ))}
      <p className="caption is-quiet">{keepText(status.keep, status.second_copy)}</p>
      <p className="caption is-quiet">{LOCKED_TEXT}</p>
    </div>
  );
}

export function BackupsSection() {
  // No cache key: the status must be fresh on every visit.
  const { state, reload, update } = useLoader(getBackupStatus);
  const [starting, setStarting] = useState(false);
  const [watching, setWatching] = useState(false);
  const [announcement, setAnnouncement] = useState("");
  const startingRef = useRef(false);
  const status = state.status === "ready" ? state.data : null;
  const busy = starting || watching;

  // A run already in progress when the page loads (or one started elsewhere) is followed too.
  // The change is taken during render, so no extra pass is needed.
  const runningOnLoad = status?.running === true;
  const [sawRunning, setSawRunning] = useState(false);
  if (runningOnLoad !== sawRunning) {
    setSawRunning(runningOnLoad);
    if (runningOnLoad) {
      setWatching(true);
    }
  }

  // One request at a time: the next poll is scheduled only after the previous one has settled.
  useEffect(() => {
    if (!watching) {
      return undefined;
    }
    let active = true;
    let failures = 0;
    let timer: ReturnType<typeof setTimeout> | undefined;

    function schedule() {
      timer = setTimeout(poll, POLL_INTERVAL_MS);
    }

    async function poll() {
      try {
        const next = await getBackupStatus();
        if (!active) {
          return;
        }
        failures = 0;
        update(() => next);
        if (next.running) {
          schedule();
          return;
        }
        setWatching(false);
        setAnnouncement(finishedText(next));
      } catch {
        // A failed poll is retried. After MAX_FAILED_POLLS in a row, polling stops and the user is told.
        if (!active) {
          return;
        }
        failures += 1;
        if (failures >= MAX_FAILED_POLLS) {
          setWatching(false);
          setAnnouncement(POLL_GAVE_UP);
          return;
        }
        schedule();
      }
    }

    schedule();
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [watching, update]);

  async function backUpNow() {
    if (startingRef.current || watching) {
      return;
    }
    startingRef.current = true;
    setStarting(true);
    setAnnouncement("");
    try {
      const next = await startBackup();
      update(() => next);
      setWatching(next.running);
      if (!next.running) {
        setAnnouncement(finishedText(next));
      }
    } catch (error) {
      if (error instanceof ApiError && error.status === CONFLICT && error.code === BACKUP_IN_PROGRESS) {
        // A run is already going: follow it without an error.
        setWatching(true);
        reload();
      } else if (error instanceof ApiError && error.code === BACKUPS_OFF) {
        reload();
      } else {
        setAnnouncement(messageFor(error));
      }
    } finally {
      startingRef.current = false;
      setStarting(false);
    }
  }

  return (
    <section className="privacy-block" aria-labelledby="privacy-backups-title">
      <h2 id="privacy-backups-title" className="section-title">
        Backups
      </h2>
      <p className="caption privacy-status" role="status">
        {announcement}
      </p>
      {state.status === "loading" ? <BackupSkeleton /> : null}
      {state.status === "error" ? (
        <LoadError message="Could not load your backup status. Check your connection and try again." onRetry={reload} />
      ) : null}
      {status !== null && !status.enabled ? <OffPanel status={status} /> : null}
      {status !== null && status.enabled ? <OnPanel status={status} busy={busy} onBackUp={() => void backUpNow()} /> : null}
    </section>
  );
}
