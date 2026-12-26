import { useEffect, useState, type ReactNode, type Ref } from "react";

// How far the page scrolls before the header turns into frosted chrome over the content below it.
const SCROLL_EDGE_PX = 4;

interface PageHeaderProps {
  title: string;
  // Set when the page moves focus to its title.
  titleRef?: Ref<HTMLHeadingElement>;
  // A quiet line under the title, e.g. today's date on Home.
  meta?: ReactNode;
  // Page actions, right-aligned beside the title (e.g. the primary "Add expense" button).
  actions?: ReactNode;
  // A toolbar row that sticks with the header (e.g. search and filters).
  toolbar?: ReactNode;
}

function useScrolledPastEdge(): boolean {
  const [scrolled, setScrolled] = useState(false);
  useEffect(() => {
    let frame = 0;
    const update = () => {
      frame = 0;
      setScrolled(window.scrollY > SCROLL_EDGE_PX);
    };
    const onScroll = () => {
      if (frame === 0) {
        frame = window.requestAnimationFrame(update);
      }
    };
    update();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => {
      window.removeEventListener("scroll", onScroll);
      if (frame !== 0) {
        window.cancelAnimationFrame(frame);
      }
    };
  }, []);
  return scrolled;
}

// The sticky page header (docs/ui-v3-spec.md §3): transparent at rest, frosted chrome once content scrolls under it.
export function PageHeader({ title, titleRef, meta, actions, toolbar }: PageHeaderProps) {
  const scrolled = useScrolledPastEdge();
  return (
    <header className={scrolled ? "page-header is-scrolled" : "page-header"}>
      <div className="page-header-row">
        <div className="page-header-titles">
          <h1 className="page-title" ref={titleRef} tabIndex={titleRef === undefined ? undefined : -1}>
            {title}
          </h1>
          {meta === undefined ? null : <p className="caption page-header-meta">{meta}</p>}
        </div>
        {actions === undefined ? null : <div className="page-header-actions">{actions}</div>}
      </div>
      {toolbar === undefined ? null : <div className="page-header-toolbar">{toolbar}</div>}
    </header>
  );
}
