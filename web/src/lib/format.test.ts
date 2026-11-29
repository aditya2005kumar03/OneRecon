import { describe, expect, it } from "vitest";
import { formatDuration, formatMoney, formatNumber, formatPct, humanize } from "./format";

describe("formatMoney (exact, from decimal strings)", () => {
  it("shows a dash for missing values", () => {
    expect(formatMoney(null)).toBe("–");
    expect(formatMoney(undefined)).toBe("–");
    expect(formatMoney("")).toBe("–");
  });
  it("formats decimal strings without float error", () => {
    expect(formatMoney("0")).toBe("0.00");
    expect(formatMoney("-1234567.890000")).toBe("-1,234,567.89");
    expect(formatMoney("99999999999.99")).toBe("99,999,999,999.99");
    expect(formatMoney("3126284.96")).toBe("3,126,284.96");
    expect(formatMoney("1234567890123456789.12")).toBe("1,234,567,890,123,456,789.12");
  });
  it("rounds half up on the string", () => {
    expect(formatMoney("0.005")).toBe("0.01");
    expect(formatMoney("2.675")).toBe("2.68"); // float would give 2.67
    expect(formatMoney("-0.004")).toBe("0.00");
    expect(formatMoney("9.999")).toBe("10.00");
  });
  it("accepts plain numbers", () => {
    expect(formatMoney(1772.72)).toBe("1,772.72");
    expect(formatMoney(0)).toBe("0.00");
  });
  it("leaves non-numeric text alone", () => {
    expect(formatMoney("n/a")).toBe("n/a");
  });
});

describe("other formatters", () => {
  it("formats counts and percentages", () => {
    expect(formatNumber(22258)).toBe("22,258");
    expect(formatNumber(null)).toBe("–");
    expect(formatPct(90.578)).toBe("90.58%");
    expect(formatPct(null)).toBe("–");
  });
  it("formats durations", () => {
    expect(formatDuration(950)).toBe("950 ms");
    expect(formatDuration(5992)).toBe("6.0 s");
    expect(formatDuration(null)).toBe("–");
  });
  it("humanizes enum labels", () => {
    expect(humanize("AMOUNT_MISMATCH")).toBe("Amount mismatch");
    expect(humanize("review_required")).toBe("Review required");
    expect(humanize("ai_accepted")).toBe("AI accepted");
    expect(humanize("ai")).toBe("AI");
  });
});
