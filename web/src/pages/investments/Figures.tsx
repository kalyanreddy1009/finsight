import type { ReactNode } from "react";
import type { ReturnReason } from "../../api/wealth";
import { Money } from "../../components/Money";
import { bpsText, reasonText } from "./labels";

export function Figure({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div>
      <dt className="caption">{label}</dt>
      <dd>{children}</dd>
    </div>
  );
}

// An amount gained or lost, with its percent when there is one. The sign carries the direction; colour repeats it.
export function Gain({ minor, bps }: { minor: number; bps: number | null }) {
  const tone = minor > 0 ? "inv-gain is-up" : minor < 0 ? "inv-gain is-down" : "inv-gain";
  return (
    <span className={tone}>
      <Money minor={minor} sign />
      {bps === null ? null : <span className="num"> ({bpsText(bps, { sign: true })})</span>}
    </span>
  );
}

// Gain on what is held now. Without a cost there is nothing to compare the value with.
export function HeldGain({ minor, bps }: { minor: number | null; bps: number | null }) {
  if (minor === null || bps === null) {
    return <span className="inv-words">Cost not added</span>;
  }
  return <Gain minor={minor} bps={bps} />;
}

interface YearlyReturnProps {
  bps: number | null;
  reason: ReturnReason | null;
  unitless: boolean;
}

export function YearlyReturn({ bps, reason, unitless }: YearlyReturnProps) {
  if (bps === null) {
    return <span className="inv-words">{reasonText(reason, unitless)}</span>;
  }
  return <span className="num">{bpsText(bps)}</span>;
}
