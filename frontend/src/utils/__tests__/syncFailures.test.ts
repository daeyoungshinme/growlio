import { describe, expect, it } from "vitest";
import { mergeSyncFailures, syncFailureKey } from "@/utils/syncFailures";

const kiwoom = {
  id: "a1",
  name: "해외 키움",
  data_source: "KIWOOM_API",
  last_sync_error: "IP 미등록",
};
const recorded = { account_id: "a1", account_name: "해외 키움", error: "IP 미등록" };

describe("mergeSyncFailures", () => {
  it("전체 갱신 결과가 없어도 서버에 기록된 실패를 보인다", () => {
    expect(mergeSyncFailures([kiwoom], [], [])).toEqual([recorded]);
  });

  it("서버 기록에 없는 전체 갱신 실패도 보인다", () => {
    const stored = { account_id: "a2", account_name: "KIS", error: "저장 실패" };
    expect(mergeSyncFailures([kiwoom], [stored], [])).toEqual([recorded, stored]);
  });

  it("같은 계좌는 서버 기록 하나만 남긴다", () => {
    expect(mergeSyncFailures([kiwoom], [{ ...recorded, error: "옛 사유" }], [])).toEqual([
      recorded,
    ]);
  });

  it("수동·성공 계좌와 이 서버가 동기화하지 않는 계좌는 뺀다", () => {
    expect(
      mergeSyncFailures(
        [
          { ...kiwoom, data_source: "MANUAL" },
          { ...kiwoom, last_sync_error: null },
          { ...kiwoom, sync_paused: true },
        ],
        [],
        [],
      ),
    ).toEqual([]);
  });

  it("닫은 실패는 숨기고 사유가 바뀌면 다시 보인다", () => {
    const dismissed = [syncFailureKey(recorded)];
    expect(mergeSyncFailures([kiwoom], [], dismissed)).toEqual([]);
    expect(
      mergeSyncFailures([{ ...kiwoom, last_sync_error: "시간 초과" }], [], dismissed),
    ).toHaveLength(1);
  });
});
