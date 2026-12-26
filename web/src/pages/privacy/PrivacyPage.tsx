import { PageHeader } from "../../components/PageHeader";
import { useDocumentTitle } from "../../hooks/useDocumentTitle";
import "../../styles/privacy.css";
import { DevicesSection } from "./DevicesSection";

// Every statement here must be true of the server: change the text when the storage, encryption or AI setup changes.
const DATA_FACTS: readonly string[] = [
  "Your ledger and statement files are stored on the computer that runs FinSight.",
  "Uploaded statement files are encrypted.",
  "The assistant uses an AI model on that computer.",
];

export function PrivacyPage() {
  useDocumentTitle("Privacy and devices");
  return (
    <div className="privacy-page" data-enter>
      <PageHeader title="Privacy and devices" />
      <DevicesSection />
      <section className="privacy-block" aria-labelledby="privacy-data-title">
        <h2 id="privacy-data-title" className="section-title">
          Your data
        </h2>
        <div className="panel">
          {DATA_FACTS.map((fact) => (
            <p key={fact}>{fact}</p>
          ))}
        </div>
      </section>
      <section className="privacy-block" aria-labelledby="privacy-backups-title">
        <h2 id="privacy-backups-title" className="section-title">
          Backups
        </h2>
        <div className="panel">
          <p>FinSight does not make backups yet.</p>
          <p>
            Until it does, make your own. Stop FinSight first, then copy the database file, any file beside it whose
            name ends in -wal, the folder of statement files and the master key. Without the master key, the statement
            files cannot be opened.
          </p>
        </div>
      </section>
    </div>
  );
}
