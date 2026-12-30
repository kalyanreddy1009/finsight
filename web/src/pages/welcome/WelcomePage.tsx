import { Link } from "react-router-dom";
import homeShot from "../../assets/welcome/home.webp";
import planShot from "../../assets/welcome/plan.webp";
import reviewShot from "../../assets/welcome/statement-review.webp";
import type { AuthStatus } from "../../auth/AuthProvider";
import { useAuth } from "../../auth/useAuth";
import { BrandLockup } from "../../components/BrandMark";
import { useDocumentTitle } from "../../hooks/useDocumentTitle";
import "../../styles/welcome.css";
import { ALSO_INSIDE, PRIVACY_POINTS, QUESTIONS, SOURCE_URL } from "./content";
import { WelcomeScene } from "./WelcomeScene";

const SCREENS = [
  {
    src: homeShot,
    title: "One number for today",
    text: "Home takes your cash, sets aside card dues, bills and goals, and shows what is left for each day of the month.",
    alt: "The Home screen: the amount safe to spend each day, this month's spending, net worth and the bills coming up.",
  },
  {
    src: reviewShot,
    title: "You have the last word",
    text: "Upload a CSV file, or a PDF statement from SBI, HDFC, ICICI or Axis. FinSight checks the balances and marks the rows that need a look. Nothing reaches your books until you say so.",
    alt: "Statement review: the rows of an uploaded statement, each with its category and an approve button.",
  },
  {
    src: planShot,
    title: "Bills and goals, before they surprise you",
    text: "Set a budget for each category, see when bills are due, and save towards a goal. Home already counts them.",
    alt: "The Plan screen: a monthly budget with a limit for each category, and the bills.",
  },
] as const;

function entry(status: AuthStatus): { to: string; label: string } {
  switch (status) {
    case "setup":
      return { to: "/sign-in", label: "Set up FinSight" };
    case "signedOut":
      return { to: "/sign-in", label: "Sign in" };
    case "signedIn":
    case "loading":
    case "unavailable":
      return { to: "/", label: "Open FinSight" };
  }
}

// The front door: what FinSight does and why it can be trusted. Shown at / until someone signs in, and always at /welcome.
export function WelcomePage() {
  useDocumentTitle("Know what you can spend today");
  const { status } = useAuth();
  const { to, label } = entry(status);
  const enter = (
    <Link className="btn btn-primary" to={to}>
      {label}
    </Link>
  );

  return (
    <div className="wl">
      <a className="skip-link" href="#welcome-main">
        Skip to content
      </a>
      <header className="wl-header chrome">
        <BrandLockup />
        <nav aria-label="On this page">
          <a href="#inside">Inside</a>
          <a href="#privacy">Privacy</a>
          <a href="#questions">Questions</a>
        </nav>
        {enter}
      </header>

      <main id="welcome-main" tabIndex={-1}>
        <section className="wl-hero" aria-labelledby="welcome-title">
          <WelcomeScene />
          <div className="wl-hero-copy">
            <h1 id="welcome-title">Know what you can spend today.</h1>
            <p>
              FinSight reads your bank statements, keeps exact books and gives you one number for each day. It all
              happens on your own computer.
            </p>
            <div className="wl-actions">
              {enter}
              <a className="btn btn-secondary" href="#inside">
                See inside
              </a>
            </div>
          </div>
        </section>

        <section id="inside" className="wl-section" aria-labelledby="inside-title">
          <h2 id="inside-title">From a bank statement to a clear answer.</h2>
          {SCREENS.map((screen) => (
            <figure className="wl-screen" key={screen.title}>
              <div className="wl-window">
                <img src={screen.src} alt={screen.alt} width="1280" height="800" loading="lazy" decoding="async" />
              </div>
              <figcaption>
                <h3>{screen.title}</h3>
                <p>{screen.text}</p>
              </figcaption>
            </figure>
          ))}
          <p className="caption">Real screens, with made-up data.</p>
        </section>

        <section className="wl-section" aria-labelledby="also-title">
          <h2 id="also-title">The rest of your money is here too.</h2>
          <dl className="wl-also">
            {ALSO_INSIDE.map((item) => (
              <div key={item.title}>
                <dt>{item.title}</dt>
                <dd>{item.text}</dd>
              </div>
            ))}
          </dl>
        </section>

        <section id="privacy" className="wl-section" aria-labelledby="privacy-title">
          <h2 id="privacy-title">Your money is nobody else’s business.</h2>
          <dl className="wl-privacy">
            {PRIVACY_POINTS.map((item) => (
              <div key={item.title}>
                <dt>{item.title}</dt>
                <dd>{item.text}</dd>
              </div>
            ))}
          </dl>
        </section>

        <section id="questions" className="wl-section wl-questions" aria-labelledby="questions-title">
          <h2 id="questions-title">Good to know</h2>
          <div className="panel">
            {QUESTIONS.map((item) => (
              <details key={item.title}>
                <summary>{item.title}</summary>
                <p>{item.text}</p>
              </details>
            ))}
          </div>
        </section>

        <section className="wl-section wl-closing" aria-labelledby="closing-title">
          <h2 id="closing-title">Start with one statement.</h2>
          <p>Add an account, upload a month, and see where you stand.</p>
          {enter}
        </section>
      </main>

      <footer className="wl-footer">
        <p>FinSight is free and open source under the MIT licence.</p>
        <nav aria-label="More about FinSight">
          <a href={SOURCE_URL} rel="noreferrer">
            Source code
          </a>
          <a href={`${SOURCE_URL}/blob/main/docs/USER_GUIDE.md`} rel="noreferrer">
            User guide
          </a>
        </nav>
      </footer>
    </div>
  );
}
