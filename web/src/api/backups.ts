import { request } from "./client";

export type SecondCopyState = "OFF" | "OK" | "FAILED" | "UNKNOWN";

export interface BackupStatus {
  enabled: boolean;
  running: boolean;
  last_backup: { created_at: string; size_bytes: number } | null;
  is_late: boolean;
  second_copy: SecondCopyState;
  missing_documents: number | null;
  last_error: { code: string; message: string; at: string } | null;
  warnings: string[];
  keep: number;
}

export async function getBackupStatus(): Promise<BackupStatus> {
  const { data } = await request<BackupStatus>("GET", "/backups/status");
  return data;
}

// Starts a backup run. The server answers 202 with the status while the run goes on.
export async function startBackup(): Promise<BackupStatus> {
  const { data } = await request<BackupStatus>("POST", "/backups");
  return data;
}
