// The object URL is revoked after a delay so the browser has time to start the download.
const REVOKE_DELAY_MS = 1000;

// Saves a blob as a file through a temporary download link. Nothing is added to the page for longer than the click.
export function saveBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), REVOKE_DELAY_MS);
}
