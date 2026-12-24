import { useId, useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import {
  completeDipBuy,
  DIP_BUY_INDEX_LABEL,
  type DipBuyEtf,
  type DipBuyReserveAccount,
  type DipBuyRule,
  type DipBuyTierState,
} from "@/api/dipBuy";
import ConfirmModal from "@/components/common/ConfirmModal";
import { FORM_LABEL, INPUT_SM, SELECT_SM } from "@/constants/inputStyles";
import { TOUCH_TARGET_MIN, TOUCH_TARGET_MIN_MOBILE_ONLY } from "@/constants/uiSizes";
import { isOverseasMarket } from "@/constants/markets";
import { invalidateDipBuyData } from "@/utils/queryInvalidation";
import { rebalancingUrl } from "@/utils/rebalancingUrl";
import { fmtKrw, fmtKrwPreview, fmtKrwPrice, fmtUsdPrice } from "@/utils/format";
import { extractErrorMessage } from "@/utils/error";
import { toast } from "@/utils/toast";
import { fmtDrawdown } from "./dipBuyFormat";

const STATE_LABEL: Record<DipBuyTierState, { text: string; className: string }> = {
  DONE: {
    text: "추매 완료",
    className: "bg-gray-100 text-gray-600 dark:bg-gray-800 dark:text-gray-300",
  },
  DUE: {
    text: "지금 추매",
    className: "bg-amber-50 text-amber-700 dark:bg-amber-950/40 dark:text-amber-300",
  },
  WAITING: {
    text: "대기",
    className: "bg-gray-50 text-gray-500 dark:bg-gray-900 dark:text-gray-400",
  },
};

/** 그 구간에 닿을 때 ETF별 예상 1주가 — 해외는 달러(실환율일 때), 국내·환율 없음은 원화 */
function tierSharePrices(etfs: readonly DipBuyEtf[], tier: number): string[] {
  return etfs.flatMap((etf) => {
    const krw = etf.tier_price_krw?.[tier];
    if (krw == null) return [];
    const usd = isOverseasMarket(etf.market) ? etf.tier_price_usd?.[tier] : undefined;
    return [`${etf.name} 약 ${usd != null ? fmtUsdPrice(usd) : fmtKrwPrice(krw)}`];
  });
}

/** 지수 규칙 하나 — 구간 상태, 지금 추매할 금액·ETF 대안, 완료 기록 */
export default function DipBuyRuleView({
  rule,
  resetPct,
  hasCandidates,
  reserveAccounts,
  fromAccounts,
  onEdit,
}: {
  rule: DipBuyRule;
  resetPct: number;
  hasCandidates: boolean;
  /** 계좌 여윳돈일 때 고른 계좌 — 2개 이상이면 "산 계좌"를 고른다 */
  reserveAccounts: readonly DipBuyReserveAccount[];
  fromAccounts: boolean;
  onEdit: () => void;
}) {
  const qc = useQueryClient();
  const amountId = useId();
  const accountId = useId();
  const [confirming, setConfirming] = useState(false);
  const [amount, setAmount] = useState("");
  const [boughtAccount, setBoughtAccount] = useState("");
  const pickAccount = fromAccounts && reserveAccounts.length > 1;
  const completeMutation = useMutation({
    mutationFn: (amountKrw: number | null) =>
      completeDipBuy(rule.id, amountKrw, pickAccount ? boughtAccount || null : null),
    onSuccess: () => {
      void invalidateDipBuyData(qc);
      toast(
        fromAccounts
          ? "추매를 기록했어요 — 계좌를 동기화하면 잔액에 반영돼요"
          : "추매를 기록했어요 — 여윳돈에서 뺐습니다",
        "success",
      );
      setConfirming(false);
    },
    onError: (e) => toast(extractErrorMessage(e, "기록에 실패했습니다"), "error"),
  });

  const due = rule.due_amount_krw > 0;
  const amountValue = amount.trim() === "" ? null : Number(amount.replace(/,/g, ""));
  const amountInvalid = amountValue != null && !(amountValue > 0);

  return (
    <section className="rounded-xl border border-gray-200 dark:border-gray-700 p-4 space-y-3">
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <h3 className="text-sm font-semibold text-gray-800 dark:text-gray-200 break-keep">
            {DIP_BUY_INDEX_LABEL[rule.index_ticker]}
            {!rule.is_active && (
              <span className="ml-2 text-xs font-normal text-gray-400">사용 안 함</span>
            )}
          </h3>
          <p className="text-xs text-gray-500 dark:text-gray-400">
            52주 고점 대비{" "}
            <span className="font-medium text-blue-600 dark:text-blue-400">
              {fmtDrawdown(rule.drawdown_pct)}
            </span>
            {" · "}여윳돈 {rule.allocation_pct}% · 남은 몫 {fmtKrw(rule.remaining_krw)}
          </p>
        </div>
        <button
          type="button"
          onClick={onEdit}
          className={`${TOUCH_TARGET_MIN_MOBILE_ONLY} shrink-0 text-xs text-blue-500 dark:text-blue-400 hover:underline`}
        >
          설정
        </button>
      </div>

      <ul className="divide-y divide-gray-100 dark:divide-gray-700 text-sm">
        {rule.tiers.map((t) => {
          const badge = STATE_LABEL[t.state];
          const prices = tierSharePrices(rule.etfs, t.tier);
          return (
            <li key={t.tier} className="py-2">
              <div className="flex items-center justify-between gap-2">
                <span className="text-gray-700 dark:text-gray-300">
                  −{t.drawdown_pct}% · 몫의 {t.ratio_pct}%
                </span>
                <span className="flex items-center gap-2">
                  <span className="text-gray-800 dark:text-gray-200">
                    {fmtKrw(t.done_amount_krw ?? t.amount_krw)}
                  </span>
                  <span className={`rounded-full px-2 py-0.5 text-xs ${badge.className}`}>
                    {badge.text}
                  </span>
                </span>
              </div>
              {prices.length > 0 && (
                <p className="mt-0.5 text-xs text-gray-500 dark:text-gray-400 break-keep">
                  1주 {prices.join(" · ")}
                </p>
              )}
            </li>
          );
        })}
      </ul>
      {rule.etfs.some((e) => (e.tier_price_krw?.length ?? 0) > 0) && (
        <p className="text-xs text-gray-400 dark:text-gray-500 break-keep">
          구간별 1주 가격은 지금 낙폭과 현재가로 계산한 추정이에요(국내 상장 ETF는 환율 변동
          미반영).
        </p>
      )}

      {due ? (
        <div className="rounded-lg bg-amber-50 dark:bg-amber-950/30 p-3 space-y-2">
          <p className="text-sm font-semibold text-amber-800 dark:text-amber-200">
            추매 {fmtKrw(rule.due_amount_krw)}
          </p>
          {rule.etfs.length > 0 ? (
            <>
              <p className="text-xs text-gray-500 dark:text-gray-400">
                계좌에 맞는 ETF 하나로 사세요
              </p>
              <ul className="space-y-2 text-xs text-gray-700 dark:text-gray-300">
                {rule.etfs.map((etf) => {
                  const overseas = isOverseasMarket(etf.market);
                  return (
                    <li key={`${etf.ticker}:${etf.market}`}>
                      <div className="flex justify-between gap-2">
                        {/* 이름만 줄인다 — 같이 자르면 좁은 화면에서 몇 주인지가 사라진다 */}
                        <span className="flex min-w-0 gap-1">
                          <span className="truncate">{etf.name}</span>
                          <span className="shrink-0">{etf.shares.toLocaleString("ko-KR")}주</span>
                        </span>
                        <span className="shrink-0">
                          {fmtKrw(etf.amount_krw)}
                          {overseas && etf.amount_usd != null && (
                            <> (약 {fmtUsdPrice(etf.amount_usd)})</>
                          )}
                        </span>
                      </div>
                      <p className="text-gray-500 dark:text-gray-400">
                        1주{" "}
                        {overseas && etf.price_usd != null
                          ? `${fmtUsdPrice(etf.price_usd)} · ${fmtKrwPrice(etf.price_krw)}`
                          : fmtKrwPrice(etf.price_krw)}
                      </p>
                    </li>
                  );
                })}
              </ul>
            </>
          ) : (
            <p className="text-xs text-gray-500 dark:text-gray-400 break-keep">
              {hasCandidates
                ? "이 지수를 추종하는 추천 후보 ETF의 시세를 받지 못했어요. 금액만큼 직접 사세요."
                : "비중 조정 › 추천에서 이 지수를 추종하는 후보 ETF를 등록하면 수량을 계산해 드려요."}{" "}
              {!hasCandidates && (
                <Link to={rebalancingUrl({ tab: "목표 조정", mode: "추천" })} className="underline">
                  후보 ETF 관리
                </Link>
              )}
            </p>
          )}
          <button
            type="button"
            onClick={() => {
              setAmount(String(Math.round(rule.due_amount_krw)));
              setBoughtAccount(reserveAccounts[0]?.account_id ?? "");
              setConfirming(true);
            }}
            className={`${TOUCH_TARGET_MIN} w-full bg-blue-600 text-white rounded-lg text-sm font-medium hover:bg-blue-700`}
          >
            추매했어요
          </button>
        </div>
      ) : (
        <p className="text-xs text-gray-500 dark:text-gray-400 break-keep">
          {rule.drawdown_pct == null
            ? "지수 낙폭을 확인하지 못해 이번엔 안내하지 않아요."
            : `지금은 추매할 구간이 없어요. 고점 대비 −${resetPct}% 이내로 회복하면 완료 기록을 지우고 다음 하락을 기다려요.`}
        </p>
      )}

      {confirming && (
        <ConfirmModal
          message={
            fromAccounts
              ? "실제로 산 금액을 확인해주세요. 이번 구간을 완료로 기록하고, 계좌 잔액에 반영될 때까지 여윳돈에서 빼 둡니다."
              : "실제로 산 금액을 확인해주세요. 이번 구간을 완료로 기록하고 여윳돈에서 뺍니다."
          }
          confirmLabel={completeMutation.isPending ? "기록 중..." : "기록하기"}
          danger={false}
          confirmDisabled={completeMutation.isPending}
          onConfirm={() => {
            if (amountInvalid || completeMutation.isPending) return;
            completeMutation.mutate(amountValue);
          }}
          onCancel={() => setConfirming(false)}
        >
          <div className="mt-3">
            <label htmlFor={amountId} className={FORM_LABEL}>
              산 금액 (원)
            </label>
            <input
              id={amountId}
              value={amount}
              onChange={(e) => setAmount(e.target.value)}
              inputMode="numeric"
              className={`${INPUT_SM} w-full`}
            />
            <p
              className={`mt-1 text-xs ${amountInvalid ? "text-red-600 dark:text-red-400" : "text-gray-500 dark:text-gray-400"}`}
            >
              {amountInvalid
                ? "0보다 큰 금액을 입력해주세요"
                : amountValue != null
                  ? fmtKrwPreview(amountValue)
                  : "비워 두면 안내 금액으로 기록해요"}
            </p>
            {pickAccount && (
              <>
                <label htmlFor={accountId} className={`${FORM_LABEL} mt-3`}>
                  산 계좌
                </label>
                <select
                  id={accountId}
                  value={boughtAccount}
                  onChange={(e) => setBoughtAccount(e.target.value)}
                  className={`${SELECT_SM} w-full`}
                >
                  {reserveAccounts.map((a) => (
                    <option key={a.account_id} value={a.account_id}>
                      {a.name}
                    </option>
                  ))}
                </select>
              </>
            )}
          </div>
        </ConfirmModal>
      )}
    </section>
  );
}
