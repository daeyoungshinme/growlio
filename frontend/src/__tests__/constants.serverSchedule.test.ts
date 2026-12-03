import { describe, it, expect } from "vitest";
import {
  autoExecutionTimeWarning,
  effectiveNotifyTime,
  overlapsServerRest,
} from "@/constants/serverSchedule";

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

describe("autoExecutionTimeWarning (plans/169 C3)", () => {
  it.each([
    ["09:00", 10, false, null],
    ["15:30", 10, false, null],
    ["15:35", 10, false, "모두 닫혀 있어 자동 실행되지"],
    ["22:25", 10, false, "모두 닫혀 있어 자동 실행되지"],
    ["08:55", 10, false, "모두 닫혀 있어 자동 실행되지"],
    ["22:30", 10, false, "겨울"],
    ["23:25", 10, false, "겨울"],
    ["23:30", 60, false, null],
    ["00:30", 10, false, "월요일"],
    ["00:55", 10, false, "서버가 쉬는 시간"],
    ["06:30", 10, false, "서버가 쉬는 시간"],
    ["18:00", 10, true, null],
    ["22:40", 10, true, null],
    ["00:30", 10, true, null],
    ["00:55", 10, true, "해외 몫"],
    ["02:00", 10, true, "아침 7시 20분 이후"],
    ["", 10, false, null],
  ])("%s + %i분, 정액 적립 %s → %s", (time, wait, dca, expected) => {
    const warning = autoExecutionTimeWarning(time, wait, dca);
    if (expected === null) expect(warning).toBeNull();
    else expect(warning).toContain(expected);
  });
});

describe("effectiveNotifyTime (plans/169 C2)", () => {
  it.each([
    ["06:30", "07:30"],
    ["07:30", "07:30"],
    ["08:30", "08:30"],
  ])("%s → %s", (saved, sent) => {
    expect(effectiveNotifyTime(saved)).toBe(sent);
  });
});
