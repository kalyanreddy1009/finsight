import { screen, within } from "@testing-library/react";
import type { UserEvent } from "@testing-library/user-event";

// Matches a <Money> element by its full text, e.g. "₹499.00". Money splits the paise into a child span, so a plain
// string matcher cannot see the whole amount.
export function moneyText(text: string): (content: string, element: Element | null) => boolean {
  return (_content, element) => element !== null && element.classList.contains("money") && element.textContent === text;
}

// Opens a row's overflow menu ("More actions for <name>") and activates one of its items.
export async function chooseMenuAction(user: UserEvent, row: HTMLElement, name: string, item: string): Promise<void> {
  await user.click(within(row).getByRole("button", { name: `More actions for ${name}` }));
  await user.click(screen.getByRole("menuitem", { name: item }));
}
