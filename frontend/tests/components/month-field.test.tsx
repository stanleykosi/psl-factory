// @vitest-environment jsdom
import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it } from "vitest";

import { MonthField } from "@/components";

import { violations } from "./a11y";

function Report({
  initial = "",
  unavailable,
}: {
  initial?: string;
  unavailable?: (month: string) => string | undefined;
}) {
  const [value, setValue] = useState(initial);
  return (
    <>
      <MonthField
        label="Report month"
        value={value}
        onChange={setValue}
        today="2026-11"
        unavailable={unavailable}
      />
      <output>{value || "empty"}</output>
      <button type="button">outside</button>
    </>
  );
}

const opener = () => screen.getByRole("button", { name: /Report month/ });
const month = (text: string) =>
  screen.getByRole("gridcell", { name: new RegExp(`^${text}( |,|$)`) });
const future = (m: string) => (m > "2026-11" ? "Not happened yet" : undefined);

describe("MonthField", () => {
  it('reads "Choose month", then the month in words; the panel is a year and twelve months', async () => {
    render(<Report />);
    expect(opener().textContent).toContain("Choose month");
    fireEvent.click(opener());
    expect(screen.getByRole("dialog", { name: "Choose a month" })).toBeTruthy();
    expect(screen.getAllByRole("gridcell")).toHaveLength(12);
    expect(screen.getAllByRole("row")).toHaveLength(3);
    expect(screen.getByText("2026")).toBeTruthy();
    expect(month("November 2026").className).toContain("is-today");
    expect(await violations()).toEqual([]);
    fireEvent.click(month("March 2026"));
    expect(screen.getByText("2026-03")).toBeTruthy();
    expect(opener().textContent).toContain("March 2026");
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("opens on the chosen month, marks it filled, and the year arrows change the year", () => {
    render(<Report initial="2025-07" />);
    expect(opener().textContent).toContain("July 2025");
    fireEvent.click(opener());
    expect(month("July 2025").getAttribute("aria-selected")).toBe("true");
    fireEvent.click(screen.getByRole("button", { name: "Next year" }));
    expect(screen.getByText("2026")).toBeTruthy();
    expect(month("July 2026").getAttribute("aria-selected")).toBe("false");
    fireEvent.click(screen.getByRole("button", { name: "Previous year" }));
    fireEvent.click(screen.getByRole("button", { name: "Previous year" }));
    fireEvent.click(month("December 2024"));
    expect(screen.getByText("2024-12")).toBeTruthy();
  });

  it("months that are not allowed are struck through with their reason and cannot be chosen", () => {
    render(<Report initial="2026-10" unavailable={future} />);
    fireEvent.click(opener());
    expect(month("December 2026").getAttribute("aria-disabled")).toBe("true");
    expect(month("December 2026").getAttribute("aria-label")).toContain(
      "Not happened yet",
    );
    fireEvent.click(month("December 2026"));
    expect(screen.getByText("2026-10")).toBeTruthy();
    expect(screen.getByRole("dialog")).toBeTruthy();
    expect(month("November 2026").getAttribute("aria-disabled")).toBeNull();
  });

  it("keys: arrows move a month or a row, Page Down a year, Enter chooses, Esc closes and returns focus", () => {
    render(<Report initial="2026-06" />);
    fireEvent.click(opener());
    expect(document.activeElement).toBe(month("June 2026"));
    fireEvent.keyDown(document.activeElement!, { key: "ArrowRight" });
    expect(document.activeElement).toBe(month("July 2026"));
    fireEvent.keyDown(document.activeElement!, { key: "ArrowDown" });
    expect(document.activeElement).toBe(month("November 2026"));
    fireEvent.keyDown(document.activeElement!, { key: "ArrowDown" });
    expect(screen.getByText("2027")).toBeTruthy();
    expect(document.activeElement).toBe(month("March 2027"));
    fireEvent.keyDown(document.activeElement!, { key: "Home" });
    expect(document.activeElement).toBe(month("January 2027"));
    fireEvent.keyDown(document.activeElement!, { key: "End" });
    expect(document.activeElement).toBe(month("April 2027"));
    fireEvent.keyDown(document.activeElement!, { key: "PageUp" });
    expect(document.activeElement).toBe(month("April 2026"));
    fireEvent.keyDown(document.activeElement!, { key: "Enter" });
    expect(screen.getByText("2026-04")).toBeTruthy();
    expect(document.activeElement).toBe(opener());
    fireEvent.click(opener());
    fireEvent.keyDown(document.activeElement!, { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByText("2026-04")).toBeTruthy();
  });

  it("a click outside closes it without changing the month; a month that is not allowed cannot be entered by key", () => {
    render(<Report initial="2026-11" unavailable={future} />);
    fireEvent.click(opener());
    fireEvent.mouseDown(screen.getByRole("button", { name: "outside" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    fireEvent.click(opener());
    fireEvent.keyDown(document.activeElement!, { key: "ArrowRight" });
    fireEvent.keyDown(document.activeElement!, { key: "Enter" });
    expect(screen.getByText("2026-11")).toBeTruthy();
    expect(screen.getByRole("dialog")).toBeTruthy();
  });
});
