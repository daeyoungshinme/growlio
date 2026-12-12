import { lazy, Suspense, useId, useMemo, useState } from "react";
import ErrorBoundary from "@/components/ErrorBoundary";
import { Layers, Plus, WandSparkles, X } from "lucide-react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ACCOUNT_TAX_TYPE_LABELS,
  AccountTaxType,
  AssetAccount,
  INVESTMENT_HORIZON_LABELS,
  InvestmentHorizon,
} from "@/api/assets";
import { fetchIndexGroupSuggestions, Portfolio, PortfolioItem } from "@/api/portfolios";
import {
  BASE_TYPE_STOCK_ONLY,
  BASE_TYPE_TOTAL_ASSETS,
  CASH_EQUIVALENT_TICKER,
} from "@/constants/assets";
import CollapsibleSection from "@/components/common/CollapsibleSection";
import InfoTip from "@/components/common/InfoTip";
import { ModalBody } from "@/components/common/Modal";
import { FORM_LABEL, INPUT_SM } from "@/constants/inputStyles";
import { CASH_TICKER } from "@/constants/assets";
import { QUERY_KEYS } from "@/constants/queryKeys";
import { portfolioOverviewAccountsQuery, portfolioOverviewQuery } from "@/api/queryOptions";
import { STALE_TIME } from "@/constants/queryConfig";
import { TOUCH_TARGET_COMPACT_MOBILE_ONLY } from "@/constants/uiSizes";
import { useCollapsible } from "@/hooks/useCollapsible";
import { useModalBehavior } from "@/hooks/useModalBehavior";
import {
  submittablePortfolioItems,
  usePortfolioItemsEditor,
} from "@/hooks/usePortfolioItemsEditor";
import { inferHorizonTaxTypeFromAccounts } from "@/utils/portfolio";
import { applyIndexGroup } from "@/utils/portfolioGroups";
import { toast } from "@/utils/toast";
const PortfolioWeightChart = lazy(() => import("./PortfolioWeightChart"));
import IndexGroupPicker from "./IndexGroupPicker";
import PortfolioAccountSelector from "./PortfolioAccountSelector";
import PortfolioGroupItemRow from "./PortfolioGroupItemRow";
import PortfolioItemRow from "./PortfolioItemRow";

interface Props {
  initial?: Portfolio | null;
  /** 신규 생성 모드(`initial`이 없을 때)에서 종목/이름/분석 대상 계좌를 미리 채울 때 사용 (예: 추천 비중 카드에서 생성). */
  initialItems?: PortfolioItem[];
  initialName?: string;
  initialAccountIds?: string[];
  accounts?: AssetAccount[]; // 주식 계좌 목록 (STOCK_KIS, STOCK_OTHER)
  onSave: (
    name: string,
    items: PortfolioItem[],
    baseType: string,
    accountIds: string[] | null,
    investmentHorizon: InvestmentHorizon | null,
    taxType: AccountTaxType | null,
  ) => void;
  onClose: () => void;
  saving?: boolean;
}

export default function UnifiedPortfolioEditor({
  initial,
  initialItems,
  initialName,
  initialAccountIds,
  accounts = [],
  onSave,
  onClose,
  saving,
}: Props) {
  const qc = useQueryClient();
  const [fillingHoldings, setFillingHoldings] = useState(false);

  const uid = useId();
  const [name, setName] = useState(initial?.name ?? initialName ?? "");
  const [baseType, setBaseType] = useState(initial?.base_type ?? BASE_TYPE_STOCK_ONLY);
  // 신규 생성 모드에서 추천 비중 카드가 넘긴 initialAccountIds의 태그가 전부 동일하면 계좌
  // 특성으로부터 투자 기간·세제 유형 초기값을 자동으로 채운다.
  const inferredTags = useMemo(() => {
    if (initial || !initialAccountIds?.length) return null;
    const matched = accounts.filter((a) => initialAccountIds.includes(a.id));
    return inferHorizonTaxTypeFromAccounts(matched);
  }, [initial, initialAccountIds, accounts]);
  const [investmentHorizon, setInvestmentHorizon] = useState<InvestmentHorizon | "">(
    initial?.investment_horizon ?? inferredTags?.horizon ?? "",
  );
  const [taxType, setTaxType] = useState<AccountTaxType | "">(
    initial?.tax_type ?? inferredTags?.taxType ?? "",
  );
  // 수정 모드거나 추천 비중 카드 등에서 계좌를 미리 선택해 넘긴 경우(계좌 태그 매칭이 이미 의미 있는 상황)엔
  // 기본으로 펼쳐두고, 완전히 새로 만드는 포트폴리오는 접어서 초심자 화면을 단순하게 유지한다.
  const [tagSectionOpen, toggleTagSection] = useCollapsible(
    !!(initial || initialAccountIds?.length),
  );
  const { dialogRef, overlayRef } = useModalBehavior(onClose);
  const {
    items,
    setItems,
    totalWeight,
    weightOk,
    itemsError,
    suggestions,
    activeRow,
    setActiveRow,
    editingRows,
    addItem,
    updateItem,
    removeItem,
    addCash,
    addRealEstate,
    addCashEquivalent,
    fillFromHoldings,
    handleTickerInput,
    selectSuggestion,
    startEditing,
    registerInputRef,
  } = usePortfolioItemsEditor(initial?.items ?? initialItems ?? []);

  // null = 모든 계좌 (동적), Set = 사용자가 명시적으로 선택한 계좌
  const [userOverrideIds, setUserOverrideIds] = useState<Set<string> | null>(() => {
    if (initial?.account_ids?.length) return new Set(initial.account_ids);
    if (initialAccountIds?.length) return new Set(initialAccountIds);
    return null;
  });

  // accounts가 바뀌어도 userOverrideIds가 null이면 항상 전체 계좌를 반영
  const selectedAccountIds = useMemo(() => {
    if (userOverrideIds === null) return new Set(accounts.map((a) => a.id));
    return userOverrideIds;
  }, [accounts, userOverrideIds]);

  const isAllSelected =
    userOverrideIds === null || accounts.every((a) => selectedAccountIds.has(a.id));

  // 캐시를 읽기만 하면 자산탭(전체)을 거치지 않고 들어온 경우 "보유 종목 데이터가 없습니다"가 뜨고, 동기화 뒤
  // stale 표시된 옛 보유로 채운다 — 신선하면 캐시, 아니면 받아 온다(plans/159 B1). 일부 계좌만 고른
  // 포트폴리오는 그 계좌 보유로만 채운다 — 전체 보유로 채우면 이 포트폴리오가 거래할 수 없는 종목이 들어간다.
  // 고른 계좌(전체 선택이면 전 계좌)를 한 요청으로 받는다 — 전체 조회는 합산 제외 계좌를 빼 분석 대상과 어긋나고,
  // 계좌마다 부르면 라우트 한도(10/분)에 걸린다(plans/160 C4·161 A)
  const handleFillFromHoldings = async () => {
    const ids = Array.from(selectedAccountIds);
    // 계좌를 모두 해제했으면 받을 곳이 없다 — 빈 결과를 "동기화 후 다시 시도"로 안내하지 않는다
    if (ids.length === 0 && !isAllSelected) {
      toast("채울 계좌를 먼저 선택해주세요.", "error");
      return;
    }
    setFillingHoldings(true);
    try {
      let overview;
      try {
        // 계좌 목록을 아직 못 받은 전체 선택은 전체 조회로
        overview =
          ids.length > 0
            ? await qc.fetchQuery(portfolioOverviewAccountsQuery(ids))
            : await qc.fetchQuery(portfolioOverviewQuery());
      } catch {
        // 실패를 "동기화 후 다시 시도"로 보이면 원인을 잘못 안내한다
        toast("보유 종목을 불러오지 못했습니다. 잠시 후 다시 시도해주세요.", "error");
        return;
      }
      fillFromHoldings(overview);
    } finally {
      setFillingHoldings(false);
    }
  };

  // "지수로 묶기"(plans/74) — 분석 대상 계좌의 보유 종목 기준 제안. 펼칠 때만 조회한다
  const [groupPickerOpen, setGroupPickerOpen] = useState(false);
  const suggestionAccountIds = isAllSelected ? null : Array.from(selectedAccountIds);
  const hasGroupItems = items.some((i) => i.group);
  const groupSuggestions = useQuery({
    queryKey: QUERY_KEYS.indexGroupSuggestions(suggestionAccountIds),
    queryFn: () => fetchIndexGroupSuggestions(suggestionAccountIds),
    // 보유 종목이 바뀌었거나 이전 응답이 남아 있을 수 있어 항상 새로 받는다(서버는 overview·ETF 프로필 캐시 재사용)
    staleTime: STALE_TIME.NONE,
    // 계좌를 모두 해제하면 빈 목록은 파라미터 없이 나가 전체 계좌 기준 제안이 온다 — 조회하지 않는다 (plans/99 B3)
    enabled: (groupPickerOpen || hasGroupItems) && suggestionAccountIds?.length !== 0,
  });
  const suggestionByKey = new Map((groupSuggestions.data?.groups ?? []).map((g) => [g.key, g]));

  function toggleAccount(id: string) {
    setUserOverrideIds((prev) => {
      const base = prev === null ? new Set(accounts.map((a) => a.id)) : prev;
      const next = new Set(base);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  function handleSubmit() {
    if (!name.trim() || !weightOk || itemsError) return;
    const accountIds = isAllSelected ? null : Array.from(selectedAccountIds);
    onSave(
      name.trim(),
      submittablePortfolioItems(items),
      baseType,
      accountIds,
      investmentHorizon || null,
      taxType || null,
    );
  }

  return (
    <ErrorBoundary variant="section">
      <div
        ref={overlayRef}
        className="fixed inset-0 bg-black/40 flex items-end sm:items-center justify-center z-60 sm:p-4 pb-16 lg:pb-0"
      >
        <div
          ref={dialogRef}
          role="dialog"
          aria-modal="true"
          aria-labelledby="portfolio-editor-title"
          className="bg-white dark:bg-gray-900 rounded-t-2xl sm:rounded-2xl border border-gray-200 dark:border-gray-700 w-full max-w-2xl max-h-[85dvh] sm:max-h-[90vh] flex flex-col"
        >
          {/* 헤더 */}
          <div className="flex items-center justify-between px-4 py-3 sm:px-6 sm:py-4 border-b border-gray-100 dark:border-gray-700 shrink-0">
            <h2
              id="portfolio-editor-title"
              className="font-semibold text-gray-800 dark:text-gray-50"
            >
              {initial ? "포트폴리오 수정" : "새 포트폴리오 만들기"}
            </h2>
            <button
              onClick={onClose}
              aria-label="닫기"
              className={`${TOUCH_TARGET_COMPACT_MOBILE_ONLY} p-2 text-gray-400 hover:text-gray-600 hover:bg-gray-50 dark:text-gray-500 dark:hover:text-gray-300 dark:hover:bg-gray-800 rounded-lg transition-colors`}
            >
              <X size={18} />
            </button>
          </div>

          <ModalBody padding="px-4 py-4 sm:px-6" className="space-y-5">
            {/* 이름 */}
            <div>
              <label htmlFor={`${uid}-name`} className={FORM_LABEL}>
                포트폴리오 이름
              </label>
              <input
                id={`${uid}-name`}
                className="w-full border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-800 text-gray-900 dark:text-gray-50 placeholder:text-gray-400 dark:placeholder:text-gray-500 rounded-lg px-3 py-2.5 sm:py-2 text-sm focus:outline-hidden focus:ring-2 focus:ring-blue-500"
                placeholder="예: 성장형 포트폴리오"
                value={name}
                onChange={(e) => setName(e.target.value)}
              />
            </div>

            {/* 기준 자산 (리밸런싱용) */}
            <div>
              <p
                id={`${uid}-base-type`}
                className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-2"
              >
                리밸런싱 기준 자산
              </p>
              <div className="flex gap-4" role="radiogroup" aria-labelledby={`${uid}-base-type`}>
                {[
                  { value: BASE_TYPE_STOCK_ONLY, label: "주식 자산만" },
                  { value: BASE_TYPE_TOTAL_ASSETS, label: "전체 자산" },
                ].map(({ value, label }) => (
                  <label
                    key={value}
                    className={`${TOUCH_TARGET_COMPACT_MOBILE_ONLY} gap-2 cursor-pointer`}
                  >
                    <input
                      type="radio"
                      name="baseType"
                      value={value}
                      checked={baseType === value}
                      onChange={() => setBaseType(value)}
                      className="accent-blue-600"
                    />
                    <span className="text-sm text-gray-700 dark:text-gray-300">{label}</span>
                  </label>
                ))}
              </div>
              <p className="text-xs text-gray-400 dark:text-gray-500 mt-1">
                백테스트에는 영향이 없어요. 백테스트는 부동산을 빼고, 현금은 수익 0으로 계산해요.
              </p>
            </div>

            {/* 목표 역산 추천 매칭용 기간/세제유형 태그 */}
            <CollapsibleSection
              label="투자 기간 · 세제 유형 설정(선택, 목표 역산 추천 매칭용)"
              isOpen={tagSectionOpen}
              onToggle={toggleTagSection}
              collapsedHint="지정하면 리밸런싱 탭의 기간별 목표 역산 추천이 이 포트폴리오에 자동 매칭됩니다."
            >
              <div className="grid grid-cols-2 gap-3">
                <select
                  className={INPUT_SM}
                  value={investmentHorizon}
                  onChange={(e) => setInvestmentHorizon(e.target.value as InvestmentHorizon | "")}
                >
                  <option value="">투자 기간 미지정</option>
                  {Object.entries(INVESTMENT_HORIZON_LABELS).map(([v, l]) => (
                    <option key={v} value={v}>
                      {l}
                    </option>
                  ))}
                </select>
                <select
                  className={INPUT_SM}
                  value={taxType}
                  onChange={(e) => setTaxType(e.target.value as AccountTaxType | "")}
                >
                  <option value="">세제 유형 미지정</option>
                  {Object.entries(ACCOUNT_TAX_TYPE_LABELS).map(([v, l]) => (
                    <option key={v} value={v}>
                      {l}
                    </option>
                  ))}
                </select>
              </div>
              <p className="text-xs text-gray-400 dark:text-gray-500 mt-1">
                지정하면 리밸런싱 탭의 기간별 목표 역산 추천이 이 포트폴리오에 자동 매칭됩니다.
                미지정 시 기준으로 지정된 계좌들의 태그가 전부 동일할 때만 자동 추론합니다.
              </p>
            </CollapsibleSection>

            {/* 종목 목록 */}
            <div>
              <div className="flex flex-wrap items-center justify-between gap-x-2 mb-2">
                <h3 className="text-sm font-medium text-gray-700 dark:text-gray-300">
                  종목 및 비중
                </h3>
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                  <button
                    type="button"
                    onClick={() => void handleFillFromHoldings()}
                    disabled={fillingHoldings}
                    className={`${TOUCH_TARGET_COMPACT_MOBILE_ONLY} disabled:opacity-50 gap-1 text-xs text-purple-600 dark:text-purple-400 hover:text-purple-700 hover:bg-purple-50 dark:hover:bg-purple-900/20 px-2 py-1 rounded-lg transition-colors`}
                  >
                    <WandSparkles size={12} /> 현재 보유 종목으로 채우기
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      // 그룹 항목이 있으면 쿼리가 이미 켜져 있어 펼침만으로는 재조회되지 않는다
                      if (!groupPickerOpen) void groupSuggestions.refetch();
                      setGroupPickerOpen((v) => !v);
                    }}
                    aria-expanded={groupPickerOpen}
                    className={`${TOUCH_TARGET_COMPACT_MOBILE_ONLY} gap-1 text-xs text-indigo-600 dark:text-indigo-400 hover:text-indigo-700 hover:bg-indigo-50 dark:hover:bg-indigo-900/20 px-2 py-1 rounded-lg transition-colors`}
                  >
                    <Layers size={12} /> 지수로 묶기
                  </button>
                  <InfoTip
                    label="지수로 묶기 설명"
                    content="같은 지수를 추종하는 종목(예: VOO·SPY·국내 S&P500 ETF)을 한 항목으로 묶어 합계 비중으로 리밸런싱합니다."
                  />
                  <span
                    className={`text-xs font-medium ${weightOk ? "text-green-600" : "text-orange-500"}`}
                  >
                    합계 {totalWeight.toFixed(1)}% {weightOk ? "✓" : "(100% 필요)"}
                  </span>
                  {itemsError && (
                    <span
                      role="alert"
                      className="text-xs font-medium text-red-600 dark:text-red-400"
                    >
                      {itemsError}
                    </span>
                  )}
                </div>
              </div>

              {groupPickerOpen && (
                <div className="mb-3">
                  <IndexGroupPicker
                    data={groupSuggestions.data}
                    isLoading={groupSuggestions.isLoading}
                    isError={groupSuggestions.isError}
                    appliedKeys={new Set(items.flatMap((i) => (i.group ? [i.group.key] : [])))}
                    onApply={(g) => setItems((prev) => applyIndexGroup(prev, g))}
                  />
                </div>
              )}

              <div className="space-y-2">
                {items.map((item, idx) =>
                  item.group ? (
                    <PortfolioGroupItemRow
                      key={idx}
                      item={item}
                      idx={idx}
                      suggestion={suggestionByKey.get(item.group.key)}
                      onChange={(i, next) => updateItem(i, { ...next, group: next.group ?? null })}
                      onRemove={removeItem}
                    />
                  ) : (
                    <PortfolioItemRow
                      key={idx}
                      item={item}
                      idx={idx}
                      isEditing={editingRows.has(idx)}
                      isActive={activeRow === idx}
                      suggestions={suggestions}
                      onRegisterInputRef={registerInputRef}
                      onTickerInput={handleTickerInput}
                      onFocus={setActiveRow}
                      onSelectSuggestion={selectSuggestion}
                      onStartEditing={startEditing}
                      onUpdateWeight={(i, weight) => updateItem(i, { weight })}
                      onRemove={removeItem}
                    />
                  ),
                )}
              </div>

              {/* 비중 도넛차트 */}
              <Suspense fallback={<div className="h-32" />}>
                <PortfolioWeightChart items={items} />
              </Suspense>

              <div className="flex flex-wrap gap-2 mt-3">
                <button
                  onClick={addItem}
                  className={`${TOUCH_TARGET_COMPACT_MOBILE_ONLY} gap-1 text-sm text-blue-600 hover:text-blue-700 px-2 py-1.5 rounded-lg hover:bg-blue-50 dark:hover:bg-blue-900/20 transition-colors`}
                >
                  <Plus size={14} /> 종목 추가
                </button>
                <button
                  onClick={addCash}
                  disabled={items.some((i) => i.ticker === CASH_TICKER)}
                  className={`${TOUCH_TARGET_COMPACT_MOBILE_ONLY} gap-1 text-sm text-gray-600 dark:text-gray-400 hover:text-gray-700 dark:hover:text-gray-300 px-2 py-1.5 rounded-lg hover:bg-gray-50 dark:hover:bg-gray-800 transition-colors disabled:opacity-40`}
                >
                  <Plus size={14} /> 현금 추가
                </button>
                <button
                  onClick={addRealEstate}
                  disabled={items.some((i) => i.market === "KR_PROPERTY")}
                  className={`${TOUCH_TARGET_COMPACT_MOBILE_ONLY} gap-1 text-sm text-amber-600 hover:text-amber-700 px-2 py-1.5 rounded-lg hover:bg-amber-50 transition-colors disabled:opacity-40`}
                >
                  <Plus size={14} /> 부동산 추가
                </button>
                <button
                  onClick={addCashEquivalent}
                  disabled={items.some((i) => i.ticker === CASH_EQUIVALENT_TICKER)}
                  className={`${TOUCH_TARGET_COMPACT_MOBILE_ONLY} gap-1 text-sm text-teal-600 hover:text-teal-700 px-2 py-1.5 rounded-lg hover:bg-teal-50 transition-colors disabled:opacity-40`}
                >
                  <Plus size={14} /> 현금성 자산 추가
                </button>
              </div>
            </div>
            {/* 분석 대상 계좌 — 주식 계좌가 2개 이상일 때만 표시 */}
            {accounts.length > 1 && (
              <PortfolioAccountSelector
                accounts={accounts}
                selectedAccountIds={selectedAccountIds}
                isAllSelected={isAllSelected}
                onToggleAccount={toggleAccount}
                onSelectAll={() => setUserOverrideIds(null)}
              />
            )}
          </ModalBody>

          {/* 하단 버튼 */}
          <div className="flex gap-3 px-4 pt-4 pb-[max(1rem,env(safe-area-inset-bottom))] sm:px-6 sm:py-4 border-t border-gray-100 dark:border-gray-700 shrink-0">
            <button
              onClick={onClose}
              className={`${TOUCH_TARGET_COMPACT_MOBILE_ONLY} flex-1 sm:flex-none px-5 py-2.5 sm:py-2 text-sm border border-gray-300 dark:border-gray-600 text-gray-600 dark:text-gray-300 rounded-lg hover:bg-gray-50 dark:hover:bg-gray-800 transition-colors`}
            >
              취소
            </button>
            <button
              onClick={handleSubmit}
              disabled={!name.trim() || !weightOk || !!itemsError || saving}
              className={`${TOUCH_TARGET_COMPACT_MOBILE_ONLY} flex-1 sm:flex-none bg-blue-600 text-white px-5 py-2.5 sm:py-2 rounded-lg text-sm font-medium hover:bg-blue-700 disabled:opacity-50 transition-colors`}
            >
              {saving ? "저장 중..." : "저장"}
            </button>
          </div>
        </div>
      </div>
    </ErrorBoundary>
  );
}
