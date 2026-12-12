import { BadgeCheck, Info, TrendingUp, TrendingDown, Lightbulb, TriangleAlert } from "lucide-react";
import type { OverseasPositionDetail, OverseasRealizedSummary } from "@/api/tax";
import { useState } from "react";
import { Link } from "react-router-dom";
import { fmtKrw } from "@/utils/format";
import { pnlColor } from "@/utils/colors";
import { useTaxSimulation, type OverseasTaxRule } from "@/hooks/useTaxSimulation";
import SegmentedControl from "@/components/common/SegmentedControl";
import { TaxPositionTable } from "./TaxPositionTable";
import { TaxSimulationCard } from "./TaxSimulationCard";
import { TaxRecommendationList } from "./TaxRecommendationList";
import { TOUCH_HEIGHT_MIN } from "@/constants/uiSizes";
import { assetManagementUrl } from "@/utils/tabUrl";

interface Props {
  positions: OverseasPositionDetail[];
  /** 올해 실현손익 자동 집계(E6, 증권사 체결 + 직접 기록한 매도) — 없거나 집계 계좌가 없으면 수기 입력만 */
  realized?: OverseasRealizedSummary | null;
  /** 실현손익 API 자체가 실패 — 0으로 계산 중임을 알린다 */
  realizedFailed?: boolean;
  /** 세금 요약 응답의 해외 양도세 공제·세율 — 없으면 훅의 폴백 상수 */
  taxRule?: OverseasTaxRule;
}

/** 키움·토스·수기 계좌는 계좌관리 › 내역 › 매수 내역에서 해외 매도를 기록하면 실현손익에 반영된다 */
const TRADE_RECORD_LINK = assetManagementUrl("내역", "매수 내역");

export default function TaxPlannerSection({ positions, realized, realizedFailed, taxRule }: Props) {
  const autoRealized = realized?.realized_gain_krw ?? null;
  const fromRecords = realized?.covered_accounts.some((a) => a.method === "TRADE_RECORD") ?? false;
  const estimated = realized?.covered_accounts.some((a) => a.estimated) ?? false;
  const {
    taxDeduction,
    taxRate,
    alreadyRealizedInput,
    setAlreadyRealizedInput,
    sellQtyMap,
    alreadyRealized,
    isManualRealized,
    profitPositions,
    lossPositions,
    totalLoss,
    remainingDeduction,
    maxTaxFreeProfit,
    currentTax,
    deductionUsedPct,
    totalSimPnl,
    hasAnyQtyInput,
    simTotalRealized,
    simTax,
    simTaxDiff,
    recommendations,
    lossHarvestRecommendations,
    handleQtyChange,
  } = useTaxSimulation(positions, autoRealized, taxRule);
  const hasAnyRecommendation = recommendations.length > 0 || lossHarvestRecommendations.length > 0;

  // 숫자 키패드(inputMode=numeric)엔 마이너스 키가 없어 손실을 입력할 수 없다 — 부호는 토글로 받고 칸엔 절댓값만
  const [realizedSign, setRealizedSign] = useState<"GAIN" | "LOSS">(() =>
    alreadyRealizedInput.trim().startsWith("-") ? "LOSS" : "GAIN",
  );
  const realizedAbsInput = alreadyRealizedInput.replace(/^\s*-/, "");
  const applyRealized = (abs: string, sign: "GAIN" | "LOSS") =>
    setAlreadyRealizedInput(abs && sign === "LOSS" ? `-${abs}` : abs);

  if (positions.length === 0) {
    return (
      <div className="mt-4 rounded-xl bg-gray-50 dark:bg-gray-800/50 p-4 text-center text-sm text-gray-400 dark:text-gray-500">
        해외 종목 보유 현황이 없습니다.
      </div>
    );
  }

  return (
    <div className="mt-4 space-y-4">
      <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
        <Lightbulb size={15} className="text-amber-500 shrink-0" />
        <span className="text-sm font-semibold text-gray-800 dark:text-gray-200">
          해외 양도세 절세 플래너
        </span>
        <span className="text-xs text-gray-400 dark:text-gray-500">
          {fmtKrw(taxDeduction)} 공제 최대 활용
        </span>
      </div>

      {/* 올해 이미 실현한 손익 입력 + 공제 현황 */}
      <div className="rounded-xl border border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-900 p-4 space-y-3">
        <div className="flex items-start gap-2 p-2.5 bg-blue-50 dark:bg-blue-900/20 rounded-lg">
          <Info size={13} className="text-blue-500 mt-0.5 shrink-0" />
          {/* 4문장 상시 안내를 핵심 한 줄로 (docs/plans/67 P1-12) */}
          <p className="text-xs text-blue-700 dark:text-blue-300 leading-relaxed">
            해외 주식 <span className="font-medium">매매 차익</span>만 계산해요. 배당금은 공제
            대상이 아니에요(15.4% 별도 원천징수). 매수 시점 환율을 반영하지 않은 추정이라 환차익만큼
            실제 과세 이익과 다를 수 있어요.
          </p>
        </div>

        {(realized?.lookup_failed || realizedFailed) && (
          <div className="flex items-start gap-2" data-testid="realized-lookup-failed" role="alert">
            <TriangleAlert size={13} className="text-red-500 mt-0.5 shrink-0" />
            <p className="text-xs text-red-700 dark:text-red-400">
              증권사 조회에 실패해 일부 계좌의 올해 실현 손익이 빠져 있어요. 아래 공제 잔여는
              실제보다 크게 보일 수 있으니, 다시 확인하거나 합계를 직접 입력하세요.
            </p>
          </div>
        )}

        {autoRealized !== null && realized ? (
          <div className="space-y-1.5" data-testid="auto-realized">
            <div className="flex items-start gap-2">
              <BadgeCheck size={13} className="text-emerald-500 mt-0.5 shrink-0" />
              <p className="text-xs text-gray-600 dark:text-gray-300">
                {fromRecords ? "증권사 체결·직접 기록한 매도 기준" : "증권사 체결 기준"} 올해 실현
                손익{" "}
                <span className={`font-semibold ${pnlColor(autoRealized)}`}>
                  {fmtKrw(autoRealized)}
                </span>
                을 자동으로 불러왔어요 (
                {realized.covered_accounts.map((a) => a.account_name).join(", ")}, {realized.as_of}{" "}
                기준).
                {estimated && " 기록한 매도 일부는 취득가를 평균단가로 추정했어요."}
              </p>
            </div>
            {realized.uncovered_accounts.length > 0 && (
              <div className="flex items-start gap-2">
                <TriangleAlert size={13} className="text-amber-500 mt-0.5 shrink-0" />
                <div className="text-xs text-amber-700 dark:text-amber-400 space-y-0.5">
                  <p>
                    아래 계좌의 실현 손익은 빠져 있어요 —{" "}
                    <Link to={TRADE_RECORD_LINK} className="underline font-medium">
                      매도 내역을 기록
                    </Link>
                    하면 자동 반영되고, 바로 확인하려면 합계를 직접 입력하세요.
                  </p>
                  <ul className="list-disc pl-4">
                    {realized.uncovered_accounts.map((a) => (
                      <li key={a.account_id}>
                        {a.account_name}: {a.reason}
                      </li>
                    ))}
                  </ul>
                </div>
              </div>
            )}
          </div>
        ) : (
          <div className="flex items-start gap-2">
            <Info size={13} className="text-gray-400 mt-0.5 shrink-0" />
            <p className="text-xs text-gray-500 dark:text-gray-400">
              올해 이미 해외 주식을 매도해 실현한 손익이 있다면 입력하세요 (양도차익만, 배당금
              제외). 없으면 0. 한국투자증권(KIS) 실전 계좌는 자동으로 불러오고, 다른 계좌는{" "}
              <Link to={TRADE_RECORD_LINK} className="underline font-medium">
                매도 내역을 기록
              </Link>
              하면 자동 반영돼요.
            </p>
          </div>
        )}

        <div className="flex flex-wrap items-center gap-2">
          <label
            htmlFor="tax-planner-realized"
            className="text-xs font-medium text-gray-600 dark:text-gray-400 shrink-0"
          >
            {autoRealized !== null ? "직접 입력 (자동값 대신)" : "올해 실현 손익 (원)"}
          </label>
          <SegmentedControl
            ariaLabel="실현 손익 부호"
            options={[
              { value: "GAIN", label: "이익" },
              { value: "LOSS", label: "손실" },
            ]}
            value={realizedSign}
            onChange={(next) => {
              setRealizedSign(next);
              applyRealized(realizedAbsInput, next);
            }}
          />
          <input
            id="tax-planner-realized"
            type="text"
            inputMode="numeric"
            value={realizedAbsInput}
            onChange={(e) => applyRealized(e.target.value.replace(/-/g, ""), realizedSign)}
            placeholder={autoRealized !== null ? String(Math.round(autoRealized)) : "0"}
            className={`flex-1 sm:flex-none sm:w-36 min-w-32 ${TOUCH_HEIGHT_MIN} border border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-800 text-gray-900 dark:text-gray-50 rounded-lg px-3 py-1.5 text-sm focus:outline-hidden focus:ring-2 focus:ring-blue-500`}
          />
          {isManualRealized && alreadyRealized !== 0 && (
            <span className={`text-xs font-medium ${pnlColor(alreadyRealized)}`}>
              {fmtKrw(alreadyRealized)}
            </span>
          )}
        </div>

        <div className="space-y-2">
          <div className="flex items-center justify-between text-xs">
            <span className="text-gray-500 dark:text-gray-400">공제 사용 현황</span>
            <span className="font-medium text-gray-700 dark:text-gray-300">
              {fmtKrw(Math.max(0, alreadyRealized))} / {fmtKrw(taxDeduction)}
            </span>
          </div>
          <div className="h-2 bg-gray-100 dark:bg-gray-700 rounded-full overflow-hidden">
            <div
              className={`h-full rounded-full transition-all ${
                deductionUsedPct >= 100
                  ? "bg-red-400"
                  : deductionUsedPct >= 70
                    ? "bg-amber-400"
                    : "bg-emerald-400"
              }`}
              style={{ width: `${deductionUsedPct}%` }}
            />
          </div>
          <div className="flex flex-wrap items-start justify-between gap-x-3 gap-y-1 break-keep">
            <div className="min-w-0">
              {alreadyRealized < taxDeduction ? (
                <span className="text-xs text-emerald-600 dark:text-emerald-400 font-medium">
                  공제 잔여 {fmtKrw(remainingDeduction)} — 세금 없이 이만큼 더 수익 실현 가능
                </span>
              ) : (
                <span className="text-xs text-red-500 dark:text-red-400 font-medium">
                  공제 초과 — 초과분에 22% 과세 (현재 예상세금 {fmtKrw(currentTax)})
                </span>
              )}
            </div>
            {totalLoss < 0 && (
              <span className="text-xs text-blue-500 dark:text-blue-400 shrink-0">
                손실 통산 시 {fmtKrw(maxTaxFreeProfit)}까지 무세 실현
              </span>
            )}
          </div>
        </div>
      </div>

      {profitPositions.length > 0 && (
        <div className="rounded-xl border border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-900 overflow-hidden">
          {/* 사용 안내가 모바일에서 hidden이었다 — 줄바꿈 허용으로 항상 표시 (docs/plans/67) */}
          <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5 px-4 py-3 border-b border-gray-100 dark:border-gray-800">
            <TrendingUp size={14} className="text-red-400" />
            <span className="text-sm font-semibold text-gray-800 dark:text-gray-200">
              수익 종목
            </span>
            <span className="order-last basis-full sm:order-0 sm:basis-auto text-xs text-gray-500 dark:text-gray-400 break-keep">
              매도 수량을 입력해 세금을 계산하세요
            </span>
            <span className="ml-auto text-xs text-gray-400 dark:text-gray-500">
              {profitPositions.length}종목
            </span>
          </div>
          <TaxPositionTable
            kind="profit"
            positions={profitPositions}
            sellQtyMap={sellQtyMap}
            remainingDeduction={remainingDeduction}
            totalLoss={totalLoss}
            hasAnyQtyInput={hasAnyQtyInput}
            handleQtyChange={handleQtyChange}
            taxRate={taxRate}
          />
        </div>
      )}

      {lossPositions.length > 0 && (
        <div className="rounded-xl border border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-900 overflow-hidden">
          <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5 px-4 py-3 border-b border-gray-100 dark:border-gray-800">
            <TrendingDown size={14} className="text-blue-400" />
            <span className="text-sm font-semibold text-gray-800 dark:text-gray-200">
              손실 종목
            </span>
            <span className="order-last basis-full sm:order-0 sm:basis-auto text-xs text-gray-500 dark:text-gray-400 break-keep">
              매도하면 손익 통산으로 수익 종목 세금이 줄어요
            </span>
            <span className="ml-auto text-xs text-gray-400 dark:text-gray-500">
              {lossPositions.length}종목
            </span>
          </div>
          <TaxPositionTable
            kind="loss"
            positions={lossPositions}
            sellQtyMap={sellQtyMap}
            remainingDeduction={remainingDeduction}
            totalLoss={totalLoss}
            hasAnyQtyInput={hasAnyQtyInput}
            handleQtyChange={handleQtyChange}
            taxRate={taxRate}
          />
        </div>
      )}

      {hasAnyQtyInput && (
        <TaxSimulationCard
          totalSimPnl={totalSimPnl}
          alreadyRealized={alreadyRealized}
          simTotalRealized={simTotalRealized}
          simTax={simTax}
          simTaxDiff={simTaxDiff}
          currentTax={currentTax}
          taxDeduction={taxDeduction}
        />
      )}

      {!hasAnyQtyInput && hasAnyRecommendation && (
        <TaxRecommendationList
          recommendations={recommendations}
          lossHarvestRecommendations={lossHarvestRecommendations}
          alreadyRealized={alreadyRealized}
          remainingDeduction={remainingDeduction}
        />
      )}

      {!hasAnyQtyInput && !hasAnyRecommendation && profitPositions.length > 0 && (
        <div
          className="rounded-xl bg-gray-50 dark:bg-gray-800/50 p-3 text-xs text-gray-500 dark:text-gray-400"
          data-testid="rec-empty"
        >
          올해 실현 {fmtKrw(alreadyRealized)} 반영 · 공제 잔여 {fmtKrw(remainingDeduction)} — 세금
          없이 실현할 수 있는 매도가 없어요(1주 수익이 잔여보다 크거나 통산할 손실 종목이 없음).
          추가 실현분은 {Math.round(taxRate * 100)}% 과세돼요.
        </div>
      )}

      {profitPositions.length === 0 && lossPositions.length === 0 && (
        <div className="rounded-xl bg-gray-50 dark:bg-gray-800/50 p-4 text-center text-xs text-gray-400 dark:text-gray-500">
          해외 종목 미실현 손익 정보가 없습니다.
        </div>
      )}
    </div>
  );
}
