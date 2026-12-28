import { expect, it } from "vitest";
import { csvCell } from "./report";
it("quotes labels, commas and line breaks without activating spreadsheet formulas", () => {
  expect(csvCell('Hall "A", Level 2')).toBe('"Hall ""A"", Level 2"');
  expect(csvCell("  =1+2")).toBe('"\'  =1+2"');
  expect(csvCell("@SUM(1,2)")).toBe('"\'@SUM(1,2)"');
  expect(csvCell(-30.5)).toBe('"-30.5"');
  expect(csvCell("a\nb")).toBe('"a\nb"');
});
