import { lazy, Suspense, useCallback } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { CalendarRange, ChevronRight } from "lucide-react";
import SegmentedControl from "@/components/common/SegmentedControl";
import SkeletonCard from "@/components/common/SkeletonCard";
import TransactionHistoryTab from "@/components/assets/TransactionHistoryTab";
import type { AssetAccount } from "@/api/assets";
import { ACCOUNT_HISTORY_SEGMENTS, type AccountHistorySegment } from "@/constants/tabs";
import { TOUCH_HEIGHT_MIN } from "@/constants/uiSizes";

const PeriodPurchasesTab = lazy(() => import("@/components/assets/PeriodPurchasesTab"));

const HISTORY_SEGMENTS = ACCOUNT_HISTORY_SEGMENTS;
type HistorySegment = AccountHistorySegment;

/** 자산 › 계좌관리 › 내역 — 입출금·배당(현금 흐름)과 기간별 매수·매도를 한 탭의 세그먼트로 묶는다
 * (plans/50 M2). 계좌 CRUD가 아닌 "기록" 화면이라 하위탭 2개를 차지할 이유가 없었고, 360px에서
 * 계좌관리 하위탭 5개가 넘치던 문제도 함께 해소된다. 세그먼트는 `?history=`로 영속. */
export default function AccountHistoryTab({ accounts }: { accounts: AssetAccount[] }) {
  const [searchParams, setSearchParams] = useSearchParams();
  const raw = searchParams.get("history");
  const segment: HistorySegment = (HISTORY_SEGMENTS as readonly string[]).includes(raw ?? "")
    ? (raw as HistorySegment)
    : HISTORY_SEGMENTS[0];
  const setSegment = useCallback(
    (next: HistorySegment) =>
      setSearchParams(
        (prev) => {
          prev.set("history", next);
          return prev;
        },
        { replace: true },
      ),
    [setSearchParams],
  );

  return (
    <div className="space-y-4">
      {/* 연간 결산(plans/261 E) — 입출금·매도 기록을 1년 단위로 묶어 본다 */}
      <Link
        to="/annual-report"
        className={`${TOUCH_HEIGHT_MIN} flex items-center justify-between gap-2 rounded-lg bg-gray-50 dark:bg-gray-800/60 px-3 text-sm text-gray-700 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-gray-800`}
      >
        <span className="inline-flex items-center gap-2">
          <CalendarRange size={16} className="text-blue-500" aria-hidden="true" />
          연간 투자 결산 보기
        </span>
        <ChevronRight size={16} className="text-gray-400" aria-hidden="true" />
      </Link>
      {/* 탭 위계 3단(페이지 pill → 계좌관리 underline → 이 화면) — segmented (docs/plans/67) */}
      <SegmentedControl
        ariaLabel="내역 종류"
        stretch
        options={HISTORY_SEGMENTS.map((v) => ({ value: v, label: v }))}
        value={segment}
        onChange={setSegment}
      />
      {segment === "현금 흐름" ? (
        <TransactionHistoryTab accounts={accounts} />
      ) : (
        <Suspense fallback={<SkeletonCard rows={3} />}>
          {/* 매수·매도가 같은 인스턴스라 칸을 바꿔도 기간·계좌 선택이 유지된다 */}
          <PeriodPurchasesTab accounts={accounts} side={segment === "매도 내역" ? "SELL" : "BUY"} />
        </Suspense>
      )}
    </div>
  );
}
