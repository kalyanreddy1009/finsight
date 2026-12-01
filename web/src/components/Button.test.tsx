import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { Button } from "./Button";

describe("Button", () => {
  it("defaults to the secondary variant and type=button", () => {
    render(<Button>Save</Button>);

    const button = screen.getByRole("button", { name: "Save" });

    expect(button.className).toContain("btn-secondary");
    expect(button.getAttribute("type")).toBe("button");
  });

  it.each(["primary", "plain", "destructive", "destructive-primary"] as const)("renders the %s variant class", (variant) => {
    render(<Button variant={variant}>Go</Button>);

    expect(screen.getByRole("button", { name: "Go" }).className).toContain(`btn-${variant}`);
  });

  it("keeps a custom class next to the variant class", () => {
    render(
      <Button variant="plain" className="sign-out-button">
        Out
      </Button>,
    );

    const { className } = screen.getByRole("button", { name: "Out" });

    expect(className).toContain("btn-plain");
    expect(className).toContain("sign-out-button");
  });
});
