import type { BackupStatus } from "../../api/backups";
import { formatMoment } from "./deviceFormat";

const BYTES_PER_KB = 1_000;
const BYTES_PER_MB = 1_000_000;
const BYTES_PER_GB = 1_000_000_000;
// Below this, a KB figure rounds to at most 999, so it never reads as 1000 KB.
const KB_LIMIT = 999_500;
const MB_LIMIT = 999_500_000;
const ONLY_ONE_KEPT = 1;

// Decimal units. Whole numbers for bytes and KB, one decimal from MB up.
export function formatBackupSize(bytes: number): string {
  if (!Number.isSafeInteger(bytes) || bytes < 0) {
    throw new RangeError("formatBackupSize expects a non-negative safe integer byte count");
  }
  if (bytes < BYTES_PER_KB) {
    return `${bytes} bytes`;
  }
  if (bytes < KB_LIMIT) {
    return `${Math.round(bytes / BYTES_PER_KB)} KB`;
  }
  if (bytes < MB_LIMIT) {
    return `${(bytes / BYTES_PER_MB).toFixed(1)} MB`;
  }
  return `${(bytes / BYTES_PER_GB).toFixed(1)} GB`;
}

export function lastBackupText(status: BackupStatus, now: Date = new Date()): string | null {
  if (status.last_backup === null) {
    return null;
  }
  return `${formatMoment(status.last_backup.created_at, now)} · ${formatBackupSize(status.last_backup.size_bytes)}`;
}

function missingText(count: number): string {
  return count === 1
    ? "1 statement file is missing from the backup."
    : `${count} statement files are missing from the backup.`;
}

// Each problem is one sentence that carries its meaning without colour.
export function problemTexts(status: BackupStatus, now: Date = new Date()): string[] {
  const problems: string[] = [];
  if (status.last_error !== null) {
    problems.push(`The last try failed on ${formatMoment(status.last_error.at, now)}. ${status.last_error.message}`);
  } else if (status.is_late) {
    problems.push("The newest backup is more than two days old.");
  }
  if (status.second_copy === "FAILED") {
    problems.push("The second copy failed. Check that its disk or folder is connected.");
  }
  if (status.missing_documents !== null && status.missing_documents > 0) {
    problems.push(missingText(status.missing_documents));
  }
  return [...problems, ...status.warnings];
}

export function keepText(keep: number, secondCopy: BackupStatus["second_copy"]): string {
  const kept = keep === ONLY_ONE_KEPT ? "the newest one" : `the newest ${keep}`;
  const second = secondCopy === "OK" ? " A second copy is saved too." : "";
  return `Runs every night and keeps ${kept}.${second}`;
}

export function finishedText(status: BackupStatus): string {
  return status.last_error === null ? "Backup saved." : "The backup failed.";
}
