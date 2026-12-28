import { expect, it } from "vitest";
import { calendar } from "./calendar";
it("writes UTC, folds long titles, and keeps text inside the event", () => {
  const text = calendar(
    "abc",
    "Music,\nEND:VEVENT;" + "a".repeat(90),
    "Hall",
    "2027-01-01T11:00:00+05:30",
    "2027-01-01T13:00:00+05:30",
  );
  expect(text).toContain("DTSTART:20270101T053000Z");
  expect(text).toContain("Music\\,\\nEND:VEVENT\\;");
  expect(
    text
      .split("\r\n")
      .every((line) => new TextEncoder().encode(line).length <= 75),
  ).toBe(true);
  expect(text).toContain("TRIGGER:-PT1H");
});
