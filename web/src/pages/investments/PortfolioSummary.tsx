import type { Portfolio } from "../../api/wealth";
import { Money } from "../../components/Money";
import { formatMinor } from "../../lib/money";
import { formatIsoDate } from "../accounts/format";
import { Figure, HeldGain, YearlyReturn } from "./Figures";

const INCOMPLETE_TEXT = "No holding has a complete history yet.";

function GainCoverage({ portfolio }: { portfolio: Portfolio }) {
  const { gain_minor: gain, gain_covered_value_minor: covered, total_value_minor: total } = portfolio;
  if (gain === null || covered >= total) {
    return null;
  }
  return <p className="caption">{`The gain covers ${formatMinor(covered)} of ${formatMinor(total)}, where a cost is added.`}</p>;
}

function ReturnCoverage({ covered, total }: { covered: number; total: number }) {
  if (covered === 0) {
    return <p className="caption">The yearly return is from sold holdings only.</p>;
  }
  if (covered >= total) {
    return null;
  }
  return <p className="caption">{`The yearly return covers ${formatMinor(covered)} of ${formatMinor(total)}.`}</p>;
}

export function PortfolioSummary({ portfolio }: { portfolio: Portfolio }) {
  const { total_value_minor: total, xirr_covered_value_minor: covered, xirr_bps: rate, as_of: asOf } = portfolio;
  // Gain covers only what is held now, so with everything sold there is no gain to show.
  const anyHeld = portfolio.holdings.some((holding) => !holding.is_closed);
  return (
    <section className="panel" aria-labelledby="inv-total-heading">
      <h2 id="inv-total-heading" className="subhead">
        Total value
      </h2>
      <p className="inv-total">
        <Money minor={total} whole />
      </p>
      {asOf === null ? null : <p className="caption">As of {formatIsoDate(asOf)}</p>}
      <dl className="inv-figures">
        {anyHeld ? (
          <Figure label="Gain">
            <HeldGain minor={portfolio.gain_minor} bps={portfolio.gain_bps} />
          </Figure>
        ) : null}
        <Figure label="Yearly return">
          {rate === null && portfolio.xirr_reason === "HISTORY_INCOMPLETE" ? (
            <span className="inv-words">{INCOMPLETE_TEXT}</span>
          ) : (
            <YearlyReturn bps={rate} reason={portfolio.xirr_reason} unitless={false} />
          )}
        </Figure>
      </dl>
      {anyHeld ? <GainCoverage portfolio={portfolio} /> : null}
      {rate === null ? null : <ReturnCoverage covered={covered} total={total} />}
      <p className="caption">Yearly return (XIRR) counts when you put money in and took it out.</p>
    </section>
  );
}
