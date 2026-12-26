import { PageHeader } from "../../components/PageHeader";
import { useDocumentTitle } from "../../hooks/useDocumentTitle";
import "../../styles/privacy.css";
import { BackupsSection } from "./BackupsSection";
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
      <BackupsSection />
    </div>
  );
}
