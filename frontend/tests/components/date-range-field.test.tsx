// @vitest-environment jsdom
import { fireEvent, render, screen, within } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it } from "vitest";

import { DateRangeField, rangeLabel, type DateRange } from "@/components";

import { violations } from "./a11y";

function Dates({
  initial = { from: "", to: "" },
  unavailable,
  min,
  max,
  past,
}: {
  initial?: DateRange;
  unavailable?: (iso: string) => string | undefined;
  min?: string;
  max?: string;
  past?: string;
}) {
  const [value, setValue] = useState(initial);
  return (
    <>
      <DateRangeField
        label="Period"
        value={value}
        onChange={setValue}
        today="2026-11-13"
        unavailable={unavailable}
        min={min}
        max={max}
        past={past}
      />
      <output>{value.from ? `${value.from} to ${value.to}` : "empty"}</output>
      <button type="button">outside</button>
    </>
  );
}

const opener = () => screen.getByRole("button", { name: /Period/ });
const open = () => fireEvent.click(opener());
const day = (text: string) =>
  screen.getByRole("gridcell", { name: new RegExp(`^${text}( |,|$)`) });
const apply = () =>
  fireEvent.click(screen.getByRole("button", { name: "Apply" }));

describe("rangeLabel", () => {
  it("writes one year once, and both years when they differ", () => {
    expect(rangeLabel({ from: "2026-11-01", to: "2026-11-30" })).toBe(
      "1 Nov – 30 Nov 2026",
    );
    expect(rangeLabel({ from: "2026-12-20", to: "2027-01-03" })).toBe(
      "20 Dec 2026 – 3 Jan 2027",
    );
    expect(rangeLabel({ from: "2026-11-05", to: "2026-11-05" })).toBe(
      "5 Nov 2026",
    );
    expect(rangeLabel({ from: "", to: "" })).toBe("");
  });
});

describe("DateRangeField", () => {
  it('reads "Choose dates" until a range is applied, then the range', async () => {
    render(<Dates />);
    expect(opener().textContent).toContain("Choose dates");
    open();
    expect(screen.getByRole("dialog", { name: "Choose dates" })).toBeTruthy();
    expect(screen.getAllByRole("grid")).toHaveLength(2);
    expect(await violations()).toEqual([]);
    fireEvent.click(day("10 November 2026"));
    fireEvent.click(day("20 November 2026"));
    expect(screen.getByText("10 Nov – 20 Nov 2026")).toBeTruthy();
    apply();
    expect(screen.getByText("2026-11-10 to 2026-11-20")).toBeTruthy();
    expect(opener().textContent).toContain("10 Nov – 20 Nov 2026");
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("shows two months side by side with the days between tinted and the two ends filled", () => {
    render(<Dates />);
    open();
    expect(screen.getByRole("grid", { name: "November 2026" })).toBeTruthy();
    expect(screen.getByRole("grid", { name: "December 2026" })).toBeTruthy();
    fireEvent.click(day("28 November 2026"));
    fireEvent.click(day("2 December 2026"));
    expect(day("28 November 2026").getAttribute("aria-selected")).toBe("true");
    expect(day("2 December 2026").getAttribute("aria-selected")).toBe("true");
    expect(day("30 November 2026").className).toContain("is-inrange");
    expect(day("1 December 2026").className).toContain("is-inrange");
    expect(day("3 December 2026").className).not.toContain("is-inrange");
  });

  it("previews the range while the pointer is over a day", () => {
    render(<Dates />);
    open();
    fireEvent.click(day("10 November 2026"));
    fireEvent.mouseEnter(day("14 November 2026"));
    expect(day("12 November 2026").className).toContain("is-inrange");
    expect(day("15 November 2026").className).not.toContain("is-inrange");
    expect(screen.getByText(/10 Nov 2026 – choose the last day/)).toBeTruthy();
    expect(
      (screen.getByRole("button", { name: "Apply" }) as HTMLButtonElement)
        .disabled,
    ).toBe(true);
  });

  it("a click before the start starts again; a third click after a full range starts again too", () => {
    render(<Dates />);
    open();
    fireEvent.click(day("20 November 2026"));
    fireEvent.click(day("10 November 2026"));
    expect(day("10 November 2026").getAttribute("aria-selected")).toBe("true");
    expect(day("20 November 2026").getAttribute("aria-selected")).toBe("false");
    expect(
      (screen.getByRole("button", { name: "Apply" }) as HTMLButtonElement)
        .disabled,
    ).toBe(true);
    fireEvent.click(day("12 November 2026"));
    expect(screen.getByText("10 Nov – 12 Nov 2026")).toBeTruthy();
    fireEvent.click(day("25 November 2026"));
    expect(screen.getByText(/25 Nov 2026 – choose the last day/)).toBeTruthy();
    fireEvent.click(day("27 November 2026"));
    apply();
    expect(screen.getByText("2026-11-25 to 2026-11-27")).toBeTruthy();
  });

  it("quick choices fill the range from today", () => {
    render(<Dates />);
    open();
    const quick = within(screen.getByRole("group", { name: "Quick choices" }));
    expect(quick.getAllByRole("button").map((b) => b.textContent)).toEqual([
      "Last 7 days",
      "Last 30 days",
      "This month",
      "Last month",
      "This quarter",
      "This year",
    ]);
    fireEvent.click(quick.getByRole("button", { name: "Last 7 days" }));
    apply();
    expect(screen.getByText("2026-11-07 to 2026-11-13")).toBeTruthy();
    open();
    fireEvent.click(
      within(screen.getByRole("group", { name: "Quick choices" })).getByRole(
        "button",
        { name: "Last month" },
      ),
    );
    apply();
    expect(screen.getByText("2026-10-01 to 2026-10-31")).toBeTruthy();
    open();
    fireEvent.click(
      within(screen.getByRole("group", { name: "Quick choices" })).getByRole(
        "button",
        { name: "This quarter" },
      ),
    );
    apply();
    expect(screen.getByText("2026-10-01 to 2026-12-31")).toBeTruthy();
    open();
    fireEvent.click(
      within(screen.getByRole("group", { name: "Quick choices" })).getByRole(
        "button",
        { name: "This year" },
      ),
    );
    apply();
    expect(screen.getByText("2026-01-01 to 2026-12-31")).toBeTruthy();
  });

  it("quick choices end at the last allowed day", () => {
    render(<Dates max="2026-11-13" />);
    open();
    fireEvent.click(screen.getByRole("button", { name: "This month" }));
    apply();
    expect(screen.getByText("2026-11-01 to 2026-11-13")).toBeTruthy();
  });

  it("keys: arrows move, Enter picks, Page Down turns the month, Esc closes without applying", () => {
    render(<Dates />);
    open();
    const start = day("13 November 2026");
    expect(document.activeElement).toBe(start);
    fireEvent.keyDown(start, { key: "ArrowRight" });
    expect(document.activeElement).toBe(day("14 November 2026"));
    fireEvent.keyDown(document.activeElement!, { key: "Enter" });
    fireEvent.keyDown(document.activeElement!, { key: "ArrowDown" });
    expect(document.activeElement).toBe(day("21 November 2026"));
    fireEvent.keyDown(document.activeElement!, { key: "PageDown" });
    expect(screen.getByRole("grid", { name: "December 2026" })).toBeTruthy();
    fireEvent.keyDown(document.activeElement!, { key: "PageDown" });
    expect(screen.getByRole("grid", { name: "January 2027" })).toBeTruthy();
    expect(document.activeElement).toBe(day("21 January 2027"));
    fireEvent.keyDown(document.activeElement!, { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByText("empty")).toBeTruthy();
    expect(document.activeElement).toBe(opener());
  });

  it("keys: Home and End go to the week ends, and Enter twice makes a range", () => {
    render(<Dates />);
    open();
    fireEvent.keyDown(document.activeElement!, { key: "Home" });
    expect(document.activeElement).toBe(day("9 November 2026"));
    fireEvent.keyDown(document.activeElement!, { key: "Enter" });
    fireEvent.keyDown(document.activeElement!, { key: "End" });
    fireEvent.keyDown(document.activeElement!, { key: " " });
    apply();
    expect(screen.getByText("2026-11-09 to 2026-11-15")).toBeTruthy();
  });

  it("days that are not allowed are struck through with their reason and cannot be chosen", () => {
    render(
      <Dates
        unavailable={(iso) =>
          iso === "2026-11-18" ? "Public holiday" : undefined
        }
        min="2026-11-05"
      />,
    );
    open();
    expect(day("18 November 2026").getAttribute("aria-label")).toContain(
      "Public holiday",
    );
    expect(day("18 November 2026").getAttribute("aria-disabled")).toBe("true");
    expect(day("4 November 2026").getAttribute("aria-disabled")).toBe("true");
    fireEvent.click(day("4 November 2026"));
    fireEvent.click(day("18 November 2026"));
    expect(screen.getByText("Choose the first day")).toBeTruthy();
    fireEvent.click(day("5 November 2026"));
    fireEvent.click(day("18 November 2026"));
    expect(screen.getByText(/choose the last day/)).toBeTruthy();
  });

  it("for past data it opens on the previous and current month and strikes through days after today", () => {
    render(<Dates past="Revenue can’t be in the future" />);
    open();
    expect(
      screen.getAllByRole("grid").map((g) => g.getAttribute("aria-label")),
    ).toEqual(["October 2026", "November 2026"]);
    expect(day("14 November 2026").getAttribute("aria-disabled")).toBe("true");
    expect(day("14 November 2026").getAttribute("aria-label")).toContain(
      "Revenue can’t be in the future",
    );
    expect(day("13 November 2026").getAttribute("aria-disabled")).not.toBe(
      "true",
    );
    fireEvent.click(day("1 October 2026"));
    fireEvent.click(day("20 November 2026"));
    expect(screen.getByText(/choose the last day/)).toBeTruthy();
    fireEvent.click(day("13 November 2026"));
    apply();
    expect(screen.getByText("2026-10-01 to 2026-11-13")).toBeTruthy();
  });

  it("for past data a range already chosen in the past opens on its own months", () => {
    render(
      <Dates
        past="Revenue can’t be in the future"
        initial={{ from: "2026-06-03", to: "2026-06-20" }}
      />,
    );
    open();
    expect(
      screen.getAllByRole("grid").map((g) => g.getAttribute("aria-label")),
    ).toEqual(["June 2026", "July 2026"]);
  });

  it("Clear empties the range; a click outside closes without applying", () => {
    render(<Dates initial={{ from: "2026-11-01", to: "2026-11-30" }} />);
    expect(opener().textContent).toContain("1 Nov – 30 Nov 2026");
    open();
    expect(day("1 November 2026").getAttribute("aria-selected")).toBe("true");
    fireEvent.click(day("3 November 2026"));
    fireEvent.mouseDown(screen.getByRole("button", { name: "outside" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(opener().textContent).toContain("1 Nov – 30 Nov 2026");
    open();
    fireEvent.click(screen.getByRole("button", { name: "Clear" }));
    expect(screen.getByText("empty")).toBeTruthy();
    expect(opener().textContent).toContain("Choose dates");
  });
});
