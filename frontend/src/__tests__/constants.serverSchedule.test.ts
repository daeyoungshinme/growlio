import { describe, it, expect } from "vitest";
import { overlapsServerRest } from "@/constants/serverSchedule";

describe("overlapsServerRest (plans/168)", () => {
  it.each([
    ["09:05", 10, false],
    ["23:30", 60, false],
    ["00:00", 60, false],
    ["00:55", 10, true],
    ["02:00", 10, true],
    ["07:19", 0, true],
    ["07:20", 0, false],
    ["23:30", 120, true],
    ["", 10, false],
  ])("%s + %i분 → %s", (time, wait, expected) => {
    expect(overlapsServerRest(time, wait)).toBe(expected);
  });
});
