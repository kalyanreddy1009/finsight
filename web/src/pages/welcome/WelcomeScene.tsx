import type { CSSProperties } from "react";
import { BrandMark } from "../../components/BrandMark";
import { EXAMPLE_DAYS_LEFT, EXAMPLE_PER_DAY, EXAMPLE_SENTENCE, EXAMPLE_SLABS, rupees } from "./example";

// Glass slabs on a misty plain with the logo ring behind them. The slab heights are the amounts they name.
export function WelcomeScene() {
  return (
    <figure className="wl-scene">
      <figcaption className="visually-hidden">{EXAMPLE_SENTENCE}</figcaption>
      <div className="wl-scene-art" aria-hidden="true">
        <BrandMark className="wl-ring" />
        <div className="wl-slabs">
          {EXAMPLE_SLABS.map((slab, index) => (
            <div
              key={slab.label}
              className={slab.isResult ? "wl-slab is-result" : "wl-slab"}
              style={{ "--slab-height": slab.height, "--slab-index": index } as CSSProperties}
            >
              <p className="wl-slab-label">
                <span>{slab.label}</span>
                <strong className="num">{slab.amount}</strong>
              </p>
              <div className="wl-slab-glass" />
            </div>
          ))}
        </div>
        <p className="wl-scene-note">
          <strong className="num">{rupees(EXAMPLE_PER_DAY)} a day</strong> for the {EXAMPLE_DAYS_LEFT} days left. Example
          figures.
        </p>
      </div>
    </figure>
  );
}
