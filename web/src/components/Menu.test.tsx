import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Menu, type MenuItem } from "./Menu";

const LABEL = "More actions for BESCOM";

function setup(overrides: Partial<Record<"edit" | "pause" | "delete", Partial<MenuItem>>> = {}) {
  const onEdit = vi.fn();
  const onPause = vi.fn();
  const onDelete = vi.fn();
  const user = userEvent.setup();
  render(
    <div>
      <button type="button">Before</button>
      <Menu
        label={LABEL}
        items={[
          { label: "Edit", onSelect: onEdit, ...overrides.edit },
          { label: "Pause", onSelect: onPause, ...overrides.pause },
          { label: "Delete", onSelect: onDelete, destructive: true, ...overrides.delete },
        ]}
      />
      <button type="button">After</button>
    </div>,
  );
  const button = screen.getByRole("button", { name: LABEL });
  return { user, button, onEdit, onPause, onDelete };
}

function menuItems(): HTMLElement[] {
  return screen.getAllByRole("menuitem");
}

afterEach(() => {
  vi.restoreAllMocks();
});

describe("Menu button", () => {
  it("is a named button that advertises a closed menu", () => {
    const { button } = setup();

    expect(button.getAttribute("aria-haspopup")).toBe("menu");
    expect(button.getAttribute("aria-expanded")).toBe("false");
    expect(screen.queryByRole("menu")).toBeNull();
  });

  it("opens on click, names the menu and focuses the first item", async () => {
    const { user, button } = setup();

    await user.click(button);

    expect(button.getAttribute("aria-expanded")).toBe("true");
    expect(screen.getByRole("menu", { name: LABEL })).toBeTruthy();
    expect(menuItems().map((item) => item.textContent)).toEqual(["Edit", "Pause", "Delete"]);
    expect(document.activeElement).toBe(menuItems()[0]);
    expect(button.getAttribute("aria-controls")).toBe(screen.getByRole("menu").id);
  });

  it("closes when the button is clicked again", async () => {
    const { user, button } = setup();
    await user.click(button);

    await user.click(button);

    expect(screen.queryByRole("menu")).toBeNull();
    expect(document.activeElement).toBe(button);
  });

  it("opens with Enter and focuses the first item", async () => {
    const { user, button } = setup();
    button.focus();

    await user.keyboard("{Enter}");

    expect(screen.getByRole("menu")).toBeTruthy();
    expect(document.activeElement).toBe(menuItems()[0]);
  });

  it("opens with Space and focuses the first item", async () => {
    const { user, button } = setup();
    button.focus();

    await user.keyboard(" ");

    expect(screen.getByRole("menu")).toBeTruthy();
    expect(document.activeElement).toBe(menuItems()[0]);
  });

  it("opens with ArrowDown on the first item", async () => {
    const { user, button } = setup();
    button.focus();

    await user.keyboard("{ArrowDown}");

    expect(document.activeElement).toBe(menuItems()[0]);
  });

  it("opens with ArrowUp on the last item", async () => {
    const { user, button } = setup();
    button.focus();

    await user.keyboard("{ArrowUp}");

    expect(document.activeElement).toBe(menuItems()[2]);
  });
});

describe("Menu keyboard navigation", () => {
  it("moves with the arrow keys and wraps at both ends", async () => {
    const { user, button } = setup();
    button.focus();
    await user.keyboard("{ArrowDown}");
    const [edit, pause, remove] = menuItems();

    await user.keyboard("{ArrowDown}");
    expect(document.activeElement).toBe(pause);
    await user.keyboard("{ArrowDown}");
    expect(document.activeElement).toBe(remove);
    await user.keyboard("{ArrowDown}");
    expect(document.activeElement).toBe(edit);
    await user.keyboard("{ArrowUp}");
    expect(document.activeElement).toBe(remove);
    await user.keyboard("{ArrowUp}");
    expect(document.activeElement).toBe(pause);
  });

  it("jumps to the first and last item with Home and End", async () => {
    const { user, button } = setup();
    button.focus();
    await user.keyboard("{ArrowDown}");
    const [edit, , remove] = menuItems();

    await user.keyboard("{End}");
    expect(document.activeElement).toBe(remove);
    await user.keyboard("{Home}");
    expect(document.activeElement).toBe(edit);
  });

  it("closes on Escape and returns focus to the button", async () => {
    const { user, button } = setup();
    button.focus();
    await user.keyboard("{ArrowDown}{ArrowDown}");

    await user.keyboard("{Escape}");

    expect(screen.queryByRole("menu")).toBeNull();
    expect(document.activeElement).toBe(button);
    expect(button.getAttribute("aria-expanded")).toBe("false");
  });

  it("closes on Tab and lets focus continue to the next control", async () => {
    const { user, button } = setup();
    button.focus();
    await user.keyboard("{ArrowDown}");

    await user.tab();

    expect(screen.queryByRole("menu")).toBeNull();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "After" }));
  });

  it("closes when the press lands outside the menu", async () => {
    const { user, button } = setup();
    await user.click(button);

    await user.click(screen.getByRole("button", { name: "Before" }));

    expect(screen.queryByRole("menu")).toBeNull();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Before" }));
  });

  it("stays open when the press lands inside the menu on its padding", async () => {
    const { user, button } = setup();
    await user.click(button);

    await user.click(screen.getByRole("menu"));

    expect(screen.getByRole("menu")).toBeTruthy();
  });
});

describe("Menu selection", () => {
  it("calls the handler once, closes, and returns focus to the button on click", async () => {
    const { user, button, onEdit, onPause, onDelete } = setup();
    await user.click(button);

    await user.click(screen.getByRole("menuitem", { name: "Pause" }));

    expect(onPause).toHaveBeenCalledTimes(1);
    expect(onEdit).not.toHaveBeenCalled();
    expect(onDelete).not.toHaveBeenCalled();
    expect(screen.queryByRole("menu")).toBeNull();
    expect(document.activeElement).toBe(button);
  });

  it("activates the focused item with Enter", async () => {
    const { user, button, onEdit } = setup();
    button.focus();
    await user.keyboard("{ArrowDown}");

    await user.keyboard("{Enter}");

    expect(onEdit).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("menu")).toBeNull();
  });

  it("activates the focused item with Space", async () => {
    const { user, button, onDelete } = setup();
    button.focus();
    await user.keyboard("{ArrowUp}");

    await user.keyboard(" ");

    expect(onDelete).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("menu")).toBeNull();
  });

  it("marks a destructive item with its own class", async () => {
    const { user, button } = setup();
    await user.click(button);

    expect(screen.getByRole("menuitem", { name: "Delete" }).classList.contains("is-destructive")).toBe(true);
    expect(screen.getByRole("menuitem", { name: "Edit" }).classList.contains("is-destructive")).toBe(false);
  });

  it("does not run a disabled item, and keeps the menu open", async () => {
    const { user, button, onPause } = setup({ pause: { disabled: true } });
    await user.click(button);

    const pause = screen.getByRole("menuitem", { name: "Pause" });
    await user.click(pause);

    expect(pause.getAttribute("aria-disabled")).toBe("true");
    expect(onPause).not.toHaveBeenCalled();
    expect(screen.getByRole("menu")).toBeTruthy();
  });
});

describe("Menu placement", () => {
  it("opens below the button when there is room", async () => {
    const { user, button } = setup();

    await user.click(button);

    expect(screen.getByRole("menu").classList.contains("is-above")).toBe(false);
  });

  it("flips above the button when the menu does not fit below", async () => {
    vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(function (this: HTMLElement) {
      const isMenu = this.getAttribute("role") === "menu";
      const rect = isMenu ? { top: 0, bottom: 120, height: 120 } : { top: window.innerHeight - 60, bottom: window.innerHeight - 20, height: 40 };
      return { x: 0, y: rect.top, left: 0, right: 40, width: 40, toJSON: () => ({}), ...rect } as DOMRect;
    });
    const { user, button } = setup();

    await user.click(button);

    expect(screen.getByRole("menu").classList.contains("is-above")).toBe(true);
  });
});
