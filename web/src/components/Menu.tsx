import { useEffect, useId, useLayoutEffect, useRef, useState, type KeyboardEvent } from "react";
import "../styles/menu.css";

export interface MenuItem {
  label: string;
  // Set when the label can change while the menu is open, so the item keeps focus.
  id?: string;
  onSelect: () => void;
  // Shown in the negative colour, for actions that remove something.
  destructive?: boolean;
  // Stays visible and focusable (so it can be discovered) but does nothing.
  disabled?: boolean;
}

interface MenuProps {
  // The accessible name of the button and the menu, e.g. "More actions for BESCOM".
  label: string;
  items: readonly MenuItem[];
  // Disables the trigger, e.g. while the row's delete confirmation is open.
  disabled?: boolean;
}

type Placement = "below" | "above";
type FirstFocus = "first" | "last";

// Gap kept between the button and the popover, and from the viewport edge.
const EDGE_GAP_PX = 8;

function MoreIcon() {
  return (
    <svg className="menu-icon" viewBox="0 0 24 24" width="20" height="20" fill="currentColor" aria-hidden="true" focusable="false">
      <circle cx="5" cy="12" r="1.8" />
      <circle cx="12" cy="12" r="1.8" />
      <circle cx="19" cy="12" r="1.8" />
    </svg>
  );
}

// The menu button pattern (WAI-ARIA APG): an icon button that opens a list of actions. The first or last item takes
// focus on open, the arrow keys move with wrap, Home and End jump, Escape returns focus to the button, Tab and an
// outside click close it.
export function Menu({ label, items, disabled = false }: MenuProps) {
  const [open, setOpen] = useState(false);
  const [placement, setPlacement] = useState<Placement>("below");
  const wrapperRef = useRef<HTMLSpanElement>(null);
  const buttonRef = useRef<HTMLButtonElement>(null);
  const menuRef = useRef<HTMLDivElement>(null);
  const itemRefs = useRef<Array<HTMLButtonElement | null>>([]);
  const firstFocusRef = useRef<FirstFocus>("first");
  const menuId = useId();

  function focusItem(index: number) {
    itemRefs.current[index]?.focus();
  }

  function openMenu(target: FirstFocus) {
    firstFocusRef.current = target;
    if (open) {
      focusItem(target === "first" ? 0 : items.length - 1);
      return;
    }
    setOpen(true);
  }

  function closeMenu() {
    setOpen(false);
    buttonRef.current?.focus();
  }

  // Before paint: flip above the button when there is no room below, then move focus into the list.
  useLayoutEffect(() => {
    if (!open) {
      return;
    }
    const button = buttonRef.current;
    const menu = menuRef.current;
    if (button === null || menu === null) {
      return;
    }
    const buttonRect = button.getBoundingClientRect();
    const menuHeight = menu.getBoundingClientRect().height;
    const roomBelow = window.innerHeight - buttonRect.bottom - EDGE_GAP_PX;
    const roomAbove = buttonRect.top - EDGE_GAP_PX;
    setPlacement(menuHeight > roomBelow && roomAbove > roomBelow ? "above" : "below");
    focusItem(firstFocusRef.current === "first" ? 0 : itemRefs.current.length - 1);
  }, [open]);

  // An outside press closes the menu without taking focus from whatever was pressed.
  useEffect(() => {
    if (!open) {
      return;
    }
    function closeOnOutside(event: Event) {
      if (wrapperRef.current !== null && event.target instanceof Node && !wrapperRef.current.contains(event.target)) {
        setOpen(false);
      }
    }
    document.addEventListener("pointerdown", closeOnOutside);
    document.addEventListener("mousedown", closeOnOutside);
    return () => {
      document.removeEventListener("pointerdown", closeOnOutside);
      document.removeEventListener("mousedown", closeOnOutside);
    };
  }, [open]);

  function handleButtonKeyDown(event: KeyboardEvent<HTMLButtonElement>) {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      openMenu("first");
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      openMenu("last");
    } else if (event.key === "Escape" && open) {
      event.preventDefault();
      event.stopPropagation();
      closeMenu();
    }
  }

  function handleMenuKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    const count = items.length;
    const current = itemRefs.current.findIndex((node) => node === document.activeElement);
    switch (event.key) {
      case "ArrowDown":
        event.preventDefault();
        focusItem((current + 1) % count);
        break;
      case "ArrowUp":
        event.preventDefault();
        focusItem((current - 1 + count) % count);
        break;
      case "Home":
        event.preventDefault();
        focusItem(0);
        break;
      case "End":
        event.preventDefault();
        focusItem(count - 1);
        break;
      case "Escape":
        event.preventDefault();
        event.stopPropagation();
        closeMenu();
        break;
      case "Tab":
        // Focus goes back to the button first, so the browser's own Tab step continues from there.
        closeMenu();
        break;
      default:
        break;
    }
  }

  function select(item: MenuItem) {
    if (item.disabled === true) {
      return;
    }
    closeMenu();
    item.onSelect();
  }

  return (
    <span className="menu" ref={wrapperRef}>
      <button
        ref={buttonRef}
        type="button"
        className="menu-button"
        aria-label={label}
        disabled={disabled}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={open ? menuId : undefined}
        onClick={() => (open ? closeMenu() : openMenu("first"))}
        onKeyDown={handleButtonKeyDown}
      >
        <MoreIcon />
      </button>
      {open ? (
        <div
          ref={menuRef}
          id={menuId}
          role="menu"
          aria-label={label}
          className={placement === "above" ? "menu-popover is-above" : "menu-popover"}
          tabIndex={-1}
          onKeyDown={handleMenuKeyDown}
        >
          {items.map((item, index) => (
            <button
              key={item.id ?? item.label}
              ref={(node) => {
                itemRefs.current[index] = node;
              }}
              type="button"
              role="menuitem"
              tabIndex={-1}
              aria-disabled={item.disabled === true ? true : undefined}
              className={item.destructive === true ? "menu-item is-destructive" : "menu-item"}
              onClick={() => select(item)}
            >
              {item.label}
            </button>
          ))}
        </div>
      ) : null}
    </span>
  );
}
