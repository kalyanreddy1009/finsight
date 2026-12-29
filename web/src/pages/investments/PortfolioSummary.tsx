import type { Portfolio } from "../../api/wealth";
import { Money } from "../../components/Money";
import { formatMinor } from "../../lib/money";
import { formatIsoDate } from "../accounts/format";
import { Figure, HeldGain, YearlyReturn } from "./Figures";
import { isUnitless } from "./labels";

export function PortfolioSummary({ portfolio }: { portfolio: Portfolio }) {
  const { total_value_minor: total, xirr_covered_value_minor: covered, xirr_bps: rate, as_of: asOf } = portfolio;
  const unitless = portfolio.holdings.every((holding) => isUnitless(holding.asset_class));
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
          <YearlyReturn bps={rate} reason={portfolio.xirr_reason} unitless={unitless} />
        </Figure>
      </dl>
      {rate !== null && covered < total ? (
        <p className="caption">{`The yearly return covers ${formatMinor(covered)} of ${formatMinor(total)}.`}</p>
      ) : null}
      <p className="caption">Yearly return (XIRR) counts when you put money in and took it out.</p>
    </section>
  );
}
