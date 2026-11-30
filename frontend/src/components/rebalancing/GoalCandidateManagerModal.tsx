import { useMemo, useState } from "react";
import { Loader2, TriangleAlert, X } from "lucide-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { fetchIndexRegion } from "@/api/assets";
import {
  updateGoalCandidateTickers,
  type AssetClass,
  type GoalCandidateTicker,
  type IndexRegion,
} from "@/api/settings";
import { DOMESTIC_MARKETS } from "@/constants";
import { TOUCH_TARGET_MIN_MOBILE_ONLY } from "@/constants/uiSizes";
import { SEARCH_DROPDOWN_HIDE_DELAY } from "@/constants/timers";
import { useStockSearch } from "@/hooks/useStockSearch";
import { useCandidateOverlap } from "@/hooks/useCandidateOverlap";
import { formatTerPct, itemKey, overlapWarningFor } from "@/utils/etfOverlap";
import { invalidateGoalRecommendationData } from "@/utils/queryInvalidation";
import { toast } from "@/utils/toast";
import { extractErrorMessage } from "@/utils/error";
import Modal, { ModalBody, ModalFooter } from "@/components/common/Modal";
import { useTimeout } from "@/hooks/useTimeout";
import { settingsQuery } from "@/api/queryOptions";

// backend app/constants.py의 MAX_GOAL_CANDIDATE_TICKERS와 동일하게 유지
const MAX_CANDIDATE_TICKERS = 20;

const ASSET_CLASS_LABELS: Record<AssetClass, string> = {
  EQUITY: "주식",
  BOND: "채권",
  CASH: "현금성",
};

interface Props {
  onClose: () => void;
}

/** 목표 역산 추천 카드의 후보 ETF 검색·추가·삭제 UI — 카드 depth 축소를 위해 별도 모달로 분리됨. */
export default function GoalCandidateManagerModal({ onClose }: Props) {
  const queryClient = useQueryClient();
  const [candidateQuery, setCandidateQuery] = useState("");
  const [showSuggestions, setShowSuggestions] = useState(false);
  const scheduleTimeout = useTimeout();
  const [pendingCandidates, setPendingCandidates] = useState<GoalCandidateTicker[] | null>(null);
  const [isResolvingRegion, setIsResolvingRegion] = useState(false);
  const { suggestions, isSearching, search, clearSuggestions } = useStockSearch();

  // 모달을 여는 시점에 백엔드가 방금 자동 추가한 큐레이션 ETF가 캐시에 아직 반영되지 않았을 수
  // 있다 — refetchOnMount로 STALE_TIME 캐시와 무관하게 항상 최신 DB 상태를 가져와, 전체교체 저장이
  // 스테일 데이터로 그 추가분을 지워버리는 것을 방지한다.
  const { data: settingsData, isFetchedAfterMount } = useQuery({
    ...settingsQuery,
    refetchOnMount: "always",
  });
  // 캐시가 있으면 data는 바로 있지만 강제 재조회는 아직일 수 있다 — 그 사이 편집하면 옛 목록 위에 쌓여
  // 저장이 방금 자동 추가된 ETF를 지운다(plans/159 B4). 열고 난 뒤 받은 목록에서만 편집·저장한다
  const savedListReady = settingsData !== undefined && isFetchedAfterMount;

  const savedCandidates = settingsData?.goal_candidate_tickers ?? [];
  const candidates = pendingCandidates ?? savedCandidates;
  // 편집 중 목록 기준 — 새 후보를 넣자마자 보유 종목·다른 후보와 겹치는지, 보수가 얼마인지 보여준다.
  const { data: overlap, isFetching: isCheckingOverlap } = useCandidateOverlap(
    candidates,
    settingsData !== undefined,
  );
  const profileByKey = useMemo(
    () => new Map((overlap?.profiles ?? []).map((p) => [itemKey(p.ticker, p.market), p])),
    [overlap],
  );

  const saveMutation = useMutation({
    mutationFn: updateGoalCandidateTickers,
    onSuccess: async () => {
      toast("후보 ETF 목록이 저장되었습니다", "success");
      setPendingCandidates(null);
      await invalidateGoalRecommendationData(queryClient);
    },
    onError: (e) => toast(extractErrorMessage(e), "error"),
  });

  const addCandidate = async (s: {
    ticker: string;
    name: string;
    market: string;
    asset_class?: AssetClass;
    index_region?: IndexRegion;
  }) => {
    setCandidateQuery("");
    clearSuggestions();
    setShowSuggestions(false);
    if (candidates.some((c) => c.ticker === s.ticker && c.market === s.market)) return;
    if (candidates.length >= MAX_CANDIDATE_TICKERS) {
      toast(`후보 ETF는 최대 ${MAX_CANDIDATE_TICKERS}개까지 등록할 수 있습니다`, "error");
      return;
    }

    const assetClass = s.asset_class ?? "EQUITY";
    let indexRegion = s.index_region;
    // 해외거래소 상장·비주식 후보는 검색 결과의 시장구분 기반 제안값으로 이미 충분 — KRX 상장
    // 주식만 실제 추종지수(국내/해외)를 서버에서 조회해 정확히 판별한다.
    if (assetClass === "EQUITY" && DOMESTIC_MARKETS.includes(s.market.toUpperCase())) {
      setIsResolvingRegion(true);
      try {
        indexRegion = (await fetchIndexRegion(s.ticker, s.market)).index_region;
      } catch {
        // 조회 실패 시 검색 결과의 기본 제안값을 그대로 사용
      } finally {
        setIsResolvingRegion(false);
      }
    }

    // 전체 교체 저장이라 저장된 목록을 모른 채 추가하면 기존 후보가 지워진다
    if (!savedListReady) {
      toast("저장된 후보를 아직 불러오지 못했습니다. 잠시 후 다시 시도해주세요.", "error");
      return;
    }
    setPendingCandidates((prev) => {
      const base = prev ?? savedCandidates;
      if (base.some((c) => c.ticker === s.ticker && c.market === s.market)) return prev;
      return [
        ...base,
        {
          ticker: s.ticker,
          name: s.name,
          market: s.market,
          asset_class: assetClass,
          index_region: indexRegion,
        },
      ];
    });
  };

  const removeCandidate = (ticker: string, market: string) => {
    if (!savedListReady) {
      toast("저장된 후보를 아직 불러오지 못했습니다. 잠시 후 다시 시도해주세요.", "error");
      return;
    }
    setPendingCandidates(candidates.filter((c) => !(c.ticker === ticker && c.market === market)));
  };

  const changeAssetClass = (ticker: string, market: string, assetClass: AssetClass) => {
    // 추가·삭제와 같은 가드 — 옛 목록을 바탕으로 바꾸면 저장 때 서버가 더한 후보가 지워진다(plans/160 C1)
    if (!savedListReady) {
      toast("저장된 후보를 아직 불러오지 못했습니다. 잠시 후 다시 시도해주세요.", "error");
      return;
    }
    setPendingCandidates(
      candidates.map((c) =>
        c.ticker === ticker && c.market === market ? { ...c, asset_class: assetClass } : c,
      ),
    );
  };

  return (
    <Modal onClose={onClose} title="후보 ETF 관리" size="sm">
      <ModalBody padding="p-4" className="space-y-3">
        <p className="text-xs text-gray-500 dark:text-gray-400">
          목표 달성 추천 비중 계산에 함께 고려할 ETF 후보를 등록합니다. ISA·연금저축·IRP 계좌는
          해외지수 추종 ETF를, 일반 계좌는 국내지수 추종 종목·ETF를 기간별 추천에서 우선 반영합니다
          — 추종지수 지역은 추가 시 자동으로 판별되며 별도 설정이 필요 없습니다. 자산군은 추가 시
          자동 제안되며, 정확하지 않으면 직접 수정할 수 있습니다.
        </p>

        {candidates.length > 0 && (
          <ul className="space-y-1">
            {candidates.map((c) => {
              const profile = profileByKey.get(itemKey(c.ticker, c.market));
              return (
                <li
                  key={`${c.ticker}-${c.market}`}
                  className="text-xs bg-purple-50 dark:bg-gray-800 border border-purple-200 dark:border-purple-800/50 rounded-2xl pl-2 pr-1 py-0.5"
                >
                  <div className="flex items-center gap-1.5">
                    <span className="text-gray-700 dark:text-gray-300 truncate">
                      {c.name} <span className="text-gray-400">({c.ticker})</span>
                    </span>
                    <div className="ml-auto flex items-center gap-1 shrink-0">
                      <select
                        value={c.asset_class ?? "EQUITY"}
                        onChange={(e) =>
                          changeAssetClass(c.ticker, c.market, e.target.value as AssetClass)
                        }
                        aria-label={`${c.name} 자산군`}
                        className="shrink-0 min-h-9 sm:min-h-0 text-xs bg-transparent border border-purple-200 dark:border-purple-800/50 rounded-full px-1.5 py-0.5 text-purple-600 dark:text-purple-400 focus:outline-hidden focus:ring-1 focus:ring-purple-500"
                      >
                        {Object.entries(ASSET_CLASS_LABELS).map(([value, label]) => (
                          <option key={value} value={value}>
                            {label}
                          </option>
                        ))}
                      </select>
                    </div>
                    <button
                      type="button"
                      onClick={() => removeCandidate(c.ticker, c.market)}
                      className={`${TOUCH_TARGET_MIN_MOBILE_ONLY} sm:p-0.5 text-gray-400 hover:text-red-500 rounded-full shrink-0`}
                      aria-label={`${c.name} 제거`}
                    >
                      <X size={12} aria-hidden="true" />
                    </button>
                  </div>
                  <CandidateOverlapInfo
                    ter={profile?.ter_pct ?? null}
                    baseIndex={profile?.base_index ?? null}
                    warning={overlapWarningFor(overlap, c.ticker, c.market)}
                  />
                </li>
              );
            })}
          </ul>
        )}
        {isCheckingOverlap && candidates.length > 0 && (
          <p className="text-xs text-gray-400 dark:text-gray-500">중복·보수 확인 중...</p>
        )}

        <div className="relative">
          <input
            value={candidateQuery}
            onChange={(e) => {
              const v = e.target.value;
              setCandidateQuery(v);
              setShowSuggestions(true);
              if (!v.trim()) {
                clearSuggestions();
                return;
              }
              search(v);
            }}
            onFocus={() => suggestions.length > 0 && setShowSuggestions(true)}
            onBlur={() =>
              scheduleTimeout(() => setShowSuggestions(false), SEARCH_DROPDOWN_HIDE_DELAY)
            }
            placeholder="추가할 ETF 종목명 또는 코드 검색"
            className="w-full border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-800 text-gray-900 dark:text-gray-50 rounded-lg px-2.5 py-1.5 text-xs focus:outline-hidden focus:ring-2 focus:ring-purple-500"
          />
          {(isSearching || isResolvingRegion) && (
            <span className="absolute right-2 top-1/2 -translate-y-1/2 text-xs text-gray-400">
              {isResolvingRegion ? "확인 중..." : "검색 중..."}
            </span>
          )}
          {showSuggestions && suggestions.length > 0 && (
            <ul
              role="listbox"
              aria-label="ETF 검색 결과"
              className="absolute z-20 left-0 right-0 bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-lg shadow-lg mt-0.5 max-h-40 overflow-y-auto"
            >
              {suggestions.map((s) => (
                <li
                  key={`${s.ticker}-${s.market}`}
                  role="option"
                  aria-selected={false}
                  tabIndex={0}
                  className="px-2.5 py-1.5 hover:bg-purple-50 dark:hover:bg-purple-950 cursor-pointer text-xs flex items-center gap-2 focus:bg-purple-50 dark:focus:bg-purple-950 focus:outline-hidden"
                  onMouseDown={() => void addCandidate(s)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" || e.key === " ") {
                      e.preventDefault();
                      void addCandidate(s);
                    }
                  }}
                >
                  <span className="font-medium text-purple-700 dark:text-purple-400">
                    {s.ticker}
                  </span>
                  <span className="text-gray-700 dark:text-gray-300">{s.name}</span>
                  <span className="text-xs text-gray-400 ml-auto">{s.market}</span>
                </li>
              ))}
            </ul>
          )}
        </div>
      </ModalBody>
      <ModalFooter>
        <button
          type="button"
          onClick={onClose}
          className={`${TOUCH_TARGET_MIN_MOBILE_ONLY} flex-1 sm:flex-none px-4 py-2 text-sm border border-gray-300 dark:border-gray-600 text-gray-600 dark:text-gray-300 rounded-lg hover:bg-gray-50 dark:hover:bg-gray-800 transition-colors`}
        >
          닫기
        </button>
        {pendingCandidates !== null && (
          <button
            type="button"
            disabled={saveMutation.isPending || !savedListReady}
            onClick={() => saveMutation.mutate(candidates)}
            className={`${TOUCH_TARGET_MIN_MOBILE_ONLY} flex-1 sm:flex-none gap-1 px-4 py-2 text-sm font-medium text-white bg-purple-600 hover:bg-purple-700 disabled:opacity-50 rounded-lg transition-colors`}
          >
            {saveMutation.isPending && <Loader2 size={12} className="animate-spin" />}
            저장
          </button>
        )}
      </ModalFooter>
    </Modal>
  );
}

function CandidateOverlapInfo({
  ter,
  baseIndex,
  warning,
}: {
  ter: number | null;
  baseIndex: string | null;
  warning: string | null;
}) {
  if (ter == null && !baseIndex && !warning) return null;
  return (
    <div className="pb-0.5 pr-1 space-y-0.5">
      {(ter != null || baseIndex) && (
        <p className="text-gray-400 dark:text-gray-500">
          {[ter != null ? `보수 ${formatTerPct(ter)}` : null, baseIndex]
            .filter(Boolean)
            .join(" · ")}
        </p>
      )}
      {warning && (
        <p className="flex items-start gap-1 text-amber-600 dark:text-amber-500">
          <TriangleAlert size={12} className="shrink-0 mt-0.5" aria-hidden="true" />
          {warning}
        </p>
      )}
    </div>
  );
}
