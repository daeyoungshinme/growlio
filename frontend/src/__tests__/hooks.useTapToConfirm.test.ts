import { describe, expect, it, vi } from "vitest";
import { act, renderHook } from "@testing-library/react";
import { useTapToConfirm } from "@/hooks/useTapToConfirm";

describe("useTapToConfirm", () => {
  it("첫 탭은 확인 대기, 두 번째 탭에서 실행한다", () => {
    const onConfirm = vi.fn();
    const { result } = renderHook(() => useTapToConfirm(onConfirm));
    act(() => result.current[1]());
    expect(result.current[0]).toBe(true);
    expect(onConfirm).not.toHaveBeenCalled();
    act(() => result.current[1]());
    expect(onConfirm).toHaveBeenCalledTimes(1);
  });

  it("시간이 지나면 확인 대기가 풀려 다시 두 번 눌러야 한다", () => {
    vi.useFakeTimers();
    try {
      const onConfirm = vi.fn();
      const { result } = renderHook(() => useTapToConfirm(onConfirm, 3000));
      act(() => result.current[1]());
      act(() => {
        vi.advanceTimersByTime(3000);
      });
      expect(result.current[0]).toBe(false);
      act(() => result.current[1]());
      expect(onConfirm).not.toHaveBeenCalled();
    } finally {
      vi.useRealTimers();
    }
  });
});
