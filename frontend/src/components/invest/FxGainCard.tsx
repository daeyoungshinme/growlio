import { useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import type { FxGainAccount } from "@/api/invest";
import { fxGainQuery } from "@/api/queryOptions";
import FxAvgRateSection from "@/components/assets/FxAvgRateSection";
import CollapsibleSection from "@/components/common/CollapsibleSection";
import EmptyState from "@/components/common/EmptyState";
import InfoTip from "@/components/common/InfoTip";
import SkeletonCard from "@/components/common/SkeletonCard";
import { TOUCH_TARGET_MIN_MOBILE_ONLY } from "@/constants/uiSizes";
import { useCollapsible } from "@/hooks/useCollapsible";
import { pnlColor } from "@/utils/colors";
import { fmtFxRate, fmtKrw, fmtPct, fmtSigned, fmtUsdWhole } from "@/utils/format";
import { syncSharedUsdRate } from "@/utils/sharedUsdRate";

function GainValue({ value }: { value: number | null }) {
  if (value === null) return <span className="text-gray-400 dark:text-gray-500">—</span>;
  return <span className={pnlColor(value)}>{fmtSigned(value, fmtKrw)}</span>;
}

function AccountRow({ account }: { account: FxGainAccount }) {
  const [editing, setEditing] = useState(false);
  const gain =
    account.deposit_gain_krw !== null && account.stock_gain_krw !== null
      ? account.deposit_gain_krw + account.stock_gain_krw
      : null;
  return (
    <li className="py-2">
      <div className="flex items-center justify-between gap-2">
        <div className="min-w-0">
          <p className="truncate text-sm text-gray-800 dark:text-gray-200">
            {account.name}
            {!account.in_total && (
              <span className="text-xs text-gray-400 dark:text-gray-500"> · 합산 제외</span>
            )}
          </p>
          {/* 예수금과 주식 매입금액을 나눠 적는다 — 합계 한 숫자는 증권사 앱의 달러 예수금으로 읽혔다(plans/259) */}
          <p className="text-xs text-gray-500 dark:text-gray-400 tabular-nums">
            {[
              account.deposit_usd > 0 && `예수금 ${fmtUsdWhole(account.deposit_usd)}`,
              account.stock_usd > 0 && `주식(매입) ${fmtUsdWhole(account.stock_usd)}`,
              account.avg_rate !== null
                ? `평균 ${fmtFxRate(account.avg_rate)}(${account.source === "BROKER" ? "자동" : "직접 입력"})`
                : "평균 환율 없음",
            ]
              .filter(Boolean)
              .join(" · ")}
          </p>
        </div>
        <div className="flex shrink-0 items-center gap-1 text-sm font-semibold tabular-nums">
          {account.avg_rate !== null && <GainValue value={gain} />}
          <button
            type="button"
            onClick={() => setEditing((v) => !v)}
            aria-expanded={editing}
            aria-label={`${account.name} 평균 환율 ${account.avg_rate === null ? "입력" : "수정"}`}
            className={`${TOUCH_TARGET_MIN_MOBILE_ONLY} px-2 text-xs font-medium text-blue-600 dark:text-blue-400`}
          >
            {editing ? "닫기" : account.avg_rate === null ? "환율 입력" : "수정"}
          </button>
        </div>
      </div>
      {editing && (
        <div className="mt-2">
          <FxAvgRateSection
            accountId={account.account_id}
            rate={account.avg_rate}
            source={account.source}
            autoSupported={account.auto_supported}
          />
        </div>
      )}
    </li>
  );
}

const ACCOUNTS_OPEN_KEY = "growlio:fxGain:accountsOpen";

/**
 * 계좌별 행은 접어 둔다(plans/254). 직접 입력할 계좌가 있으면 처음엔 펼치고, 사용자가 고른 상태는 기억한다 —
 * 훅이 데이터를 보고 처음 상태를 정하도록 데이터가 생긴 뒤에만 렌더한다
 */
function AccountList({
  accounts,
  initialOpen,
}: {
  accounts: FxGainAccount[];
  initialOpen: boolean;
}) {
  const [open, toggle] = useCollapsible(initialOpen, ACCOUNTS_OPEN_KEY);
  return (
    <CollapsibleSection
      isOpen={open}
      onToggle={toggle}
      label={`계좌별 보기 (${accounts.length}개)`}
    >
      <ul className="divide-y divide-gray-100 dark:divide-gray-800">
        {accounts.map((account) => (
          <AccountRow key={account.account_id} account={account} />
        ))}
      </ul>
    </CollapsibleSection>
  );
}

/** 계획 › 환전 탭의 환차손익(plans/228) — 환전 계획과 별개 조회라 해외 포트폴리오가 없어도 보인다. */
export default function FxGainCard() {
  const qc = useQueryClient();
  const { data, isLoading, refetch, dataUpdatedAt } = useQuery(fxGainQuery(null));

  // 여기서 받은 실환율이 더 새로우면 앱 전역 환율도 맞춘다(plans/134와 같은 규칙, 실환율이 없으면 null)
  const liveRate = data?.current_rate;
  useEffect(() => {
    syncSharedUsdRate(qc, liveRate, true, dataUpdatedAt);
  }, [qc, liveRate, dataUpdatedAt]);

  if (isLoading) return <SkeletonCard rows={3} height="h-5" />;
  if (!data) {
    return (
      <EmptyState
        title="환차손익을 불러오지 못했습니다."
        action={{ label: "다시 시도", onClick: () => void refetch() }}
        compact
      />
    );
  }
  if (data.accounts.length === 0) return null;
  const missing = data.accounts.filter((a) => a.in_total && a.avg_rate === null);
  const autoMissing = missing.some((a) => a.auto_supported);
  const manualMissing = missing.some((a) => !a.auto_supported);

  return (
    <div className="space-y-3 border-b border-gray-100 dark:border-gray-800 pb-5">
      <div className="flex items-center gap-1">
        <h3 className="text-sm font-semibold text-gray-900 dark:text-gray-100">환차손익</h3>
        <InfoTip
          label="환차손익 계산 기준"
          content="달러 × (현재 환율 − 평균 환전 환율)로 계산한 추정입니다. 배당·매매·이체로 늘거나 줄어든 달러에도 같은 평균을 씁니다. 주가가 오른 부분에 붙은 환율 효과와 이미 원화로 바꾼 달러의 손익은 넣지 않습니다. 주식 평가손익은 환율 변동을 뺀 값이라 이 금액과 겹치지 않습니다."
        />
      </div>

      {data.avg_rate !== null && (
        <>
          <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
            <p className="text-2xl font-bold tabular-nums">
              <GainValue value={data.total_gain_krw} />
            </p>
            <p className="text-sm text-gray-600 dark:text-gray-300 tabular-nums">
              평균 {fmtFxRate(data.avg_rate)} → 현재{" "}
              {data.current_rate !== null ? fmtFxRate(data.current_rate) : "—"}
              {data.gain_pct !== null && (
                <span className={pnlColor(data.gain_pct)}> ({fmtPct(data.gain_pct)})</span>
              )}
            </p>
          </div>
          {data.current_rate === null && (
            <p className="text-xs text-amber-600 dark:text-amber-400">
              현재 환율을 불러오지 못해 손익을 계산하지 않았습니다.
            </p>
          )}
          <dl className="grid grid-cols-2 gap-2">
            {[
              { label: "달러 예수금", usd: data.deposit_usd, gain: data.deposit_gain_krw },
              { label: "미국 주식(매입금액)", usd: data.stock_usd, gain: data.stock_gain_krw },
            ].map(({ label, usd, gain }) => (
              <div key={label} className="rounded-lg bg-gray-50 dark:bg-gray-800/60 px-3 py-2">
                <dt className="text-xs text-gray-500 dark:text-gray-400">
                  {label} {fmtUsdWhole(usd)}
                </dt>
                <dd className="text-sm font-semibold tabular-nums">
                  <GainValue value={gain} />
                </dd>
              </div>
            ))}
          </dl>
        </>
      )}

      {data.missing_rate_count > 0 && (
        <p className="text-xs text-gray-500 dark:text-gray-400">
          평균 환전 환율을 모르는 계좌 {data.missing_rate_count}개(
          {fmtUsdWhole(data.missing_rate_usd)})는 합계에서 뺐습니다.
          {autoMissing && " 메리츠·키움은 동기화하면 환전 내역으로 자동 계산합니다."}
          {manualMissing && " 환율을 입력하면 함께 계산합니다."}
        </p>
      )}

      <AccountList accounts={data.accounts} initialOpen={manualMissing} />
    </div>
  );
}
