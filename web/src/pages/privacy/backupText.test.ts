import { describe, expect, it } from "vitest";
import type { BackupStatus } from "../../api/backups";
import { finishedText, formatBackupSize, keepText, lastBackupText, problemTexts } from "./backupText";

const NOW = new Date(2026, 11, 26, 10, 0);

function status(overrides: Partial<BackupStatus> = {}): BackupStatus {
  return {
    enabled: true,
    running: false,
    last_backup: null,
    is_late: false,
    second_copy: "OFF",
    missing_documents: 0,
    last_error: null,
    warnings: [],
    keep: 14,
    ...overrides,
  };
}

describe("formatBackupSize", () => {
  it.each([
    [0, "0 bytes"],
    [812, "812 bytes"],
    [4_000, "4 KB"],
    [999_499, "999 KB"],
    [999_500, "1.0 MB"],
    [20_900_000, "20.9 MB"],
    [1_200_000_000, "1.2 GB"],
  ])("formats %i bytes as %s", (bytes, text) => {
    expect(formatBackupSize(bytes)).toBe(text);
  });

  it("rejects a negative or non-integer size", () => {
    expect(() => formatBackupSize(-1)).toThrow(RangeError);
    expect(() => formatBackupSize(1.5)).toThrow(RangeError);
  });
});

describe("lastBackupText", () => {
  it("is null when there is no backup", () => {
    expect(lastBackupText(status(), NOW)).toBeNull();
  });

  it("joins the moment and the size with a middot", () => {
    const text = lastBackupText(
      status({ last_backup: { created_at: new Date(2026, 11, 26, 2, 0).toISOString(), size_bytes: 20_900_000 } }),
      NOW,
    );

    expect(text).toContain("26 Dec");
    expect(text).toMatch(/ · 20\.9 MB$/);
  });
});

describe("problemTexts", () => {
  it("has no problems for a healthy backup", () => {
    expect(problemTexts(status(), NOW)).toEqual([]);
  });

  it("names the failed try with its time and message", () => {
    const at = new Date(2026, 11, 25, 2, 0).toISOString();

    const texts = problemTexts(status({ last_error: { code: "DISK_FULL", message: "The disk is full.", at } }), NOW);

    expect(texts).toHaveLength(1);
    expect(texts[0]).toMatch(/^The last try failed on 25 Dec, /);
    expect(texts[0]).toMatch(/\. The disk is full\.$/);
  });

  it("reports a late backup only when there is no error", () => {
    expect(problemTexts(status({ is_late: true }), NOW)).toEqual(["The newest backup is more than two days old."]);
    const at = new Date(2026, 11, 25, 2, 0).toISOString();
    const texts = problemTexts(status({ is_late: true, last_error: { code: "X", message: "Y.", at } }), NOW);
    expect(texts.some((text) => text.startsWith("The newest backup"))).toBe(false);
  });

  it("reports a failed second copy", () => {
    expect(problemTexts(status({ second_copy: "FAILED" }), NOW)).toEqual([
      "The second copy failed. Check that its disk or folder is connected.",
    ]);
  });

  it("counts missing statement files in the singular and the plural", () => {
    expect(problemTexts(status({ missing_documents: 1 }), NOW)).toEqual([
      "1 statement file is missing from the backup.",
    ]);
    expect(problemTexts(status({ missing_documents: 3 }), NOW)).toEqual([
      "3 statement files are missing from the backup.",
    ]);
  });

  it("ignores a missing count of null or zero", () => {
    expect(problemTexts(status({ missing_documents: null }), NOW)).toEqual([]);
    expect(problemTexts(status({ missing_documents: 0 }), NOW)).toEqual([]);
  });

  it("shows every warning as it is, after the other problems", () => {
    const texts = problemTexts(
      status({ missing_documents: 2, warnings: ["Keep the key file safe.", "Check the folder."] }),
      NOW,
    );

    expect(texts).toEqual([
      "2 statement files are missing from the backup.",
      "Keep the key file safe.",
      "Check the folder.",
    ]);
  });
});

describe("keepText", () => {
  it("states the count of kept backups", () => {
    expect(keepText(14, "OFF")).toBe("Runs every night and keeps the newest 14.");
  });

  it("adds the second-copy sentence only when the second copy is OK", () => {
    expect(keepText(14, "OK")).toBe("Runs every night and keeps the newest 14. A second copy is saved too.");
    expect(keepText(14, "FAILED")).toBe("Runs every night and keeps the newest 14.");
  });

  it("words a single kept backup", () => {
    expect(keepText(1, "OFF")).toBe("Runs every night and keeps the newest one.");
  });
});

describe("finishedText", () => {
  it("says the backup failed only when there is a last error", () => {
    expect(finishedText(status())).toBe("Backup saved.");
    const at = new Date(2026, 11, 25, 2, 0).toISOString();
    expect(finishedText(status({ last_error: { code: "X", message: "Y.", at } }))).toBe("The backup failed.");
  });
});
