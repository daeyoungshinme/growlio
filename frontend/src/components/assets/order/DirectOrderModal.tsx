import { useId, useMemo, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import Modal, { ModalBody, ModalFooter } from "@/components/common/Modal";
import ConfirmModal from "@/components/common/ConfirmModal";
import SegmentedControl from "@/components/common/SegmentedControl";
import { fetchStockPrice, syncAccount, type AssetAccount } from "@/api/assets";
import { fetchMarketStatus } from "@/api/orders";
import { fetchBrokerBalance, type ExecutionOrderItem } from "@/api/rebalancing";
import { QUERY_KEYS } from "@/constants/queryKeys";
import { STALE_TIME } from "@/constants/queryConfig";
import { FORM_LABEL, INPUT_SM } from "@/constants/inputStyles";
import { TOUCH_TARGET_COMPACT_MOBILE_ONLY, TOUCH_TARGET_MIN } from "@/constants/uiSizes";
import { isOverseasMarket } from "@/constants/markets";
import { useDirectOrder } from "@/hooks/useDirectOrder";
import { useExchangeRate } from "@/hooks/useExchangeRate";
import { SYNC_PAUSED_MESSAGE, usesMockTrading } from "@/utils/accounts";
import { extractErrorMessage } from "@/utils/error";
import { fmtKrw, fmtUsd, fmtUsdPrice } from "@/utils/format";
import { invalidateSyncData } from "@/utils/queryInvalidation";
import { rebalancingUrl } from "@/utils/rebalancingUrl";
import { toast } from "@/utils/toast";
import DirectOrderResult from "./DirectOrderResult";
import DirectOrderStockField from "./DirectOrderStockField";
import {
  OVERSEAS_MARKET_LIMIT_BUFFER_PCT,
  acceptedSellQty,
  availableNativeAmount,
  avgPriceLabel,
  defaultOrderType,
  limitPriceWarning,
  maxBuyQty,
  orderBlockReason,
  orderConfirmMessage,
  orderHoldingKey,
  parseLimitPrice,
  type OrderHolding,
  type OrderSide,
  type OrderStock,
  type OrderType,
} from "./directOrder";

interface Props {
  account: AssetAccount;
  holdings: OrderHolding[];
  /** 보유 행에서 열면 종목·방향이 정해진 채로 연다. 없으면 새 종목 검색 매수 */
  initial?: { stock: OrderStock; side: OrderSide } | null;
  onClose: () => void;
}

const SIDE_OPTIONS = [
  { value: "BUY", label: "매수" },
  { value: "SELL", label: "매도" },
] as const satisfies readonly { value: OrderSide; label: string }[];

const HISTORY_URL = rebalancingUrl({ tab: "이력" });

const TYPE_OPTIONS = [
  { value: "MARKET", label: "시장가" },
  { value: "LIMIT", label: "지정가" },
] as const satisfies readonly { value: OrderType; label: string }[];

export default function DirectOrderModal({ account, holdings, initial, onClose }: Props) {
  const formId = useId();
  const qtyId = useId();
  const priceId = useId();
  const rate = useExchangeRate();
  const locked = !!initial;

  const [side, setSide] = useState<OrderSide>(initial?.side ?? "BUY");
  const [stock, setStock] = useState<OrderStock | null>(initial?.stock ?? null);
  const [qty, setQty] = useState("");
  const [orderType, setOrderType] = useState<OrderType>(
    initial ? defaultOrderType(initial.stock.market) : "MARKET",
  );
  // 지정가 칸은 사용자가 고치기 전까지 현재가를 따른다(빈 칸 = 현재가로 채움)
  const [limitInput, setLimitInput] = useState<string | null>(null);
  const [confirming, setConfirming] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  const order = useDirectOrder(account.id);
  const queryClient = useQueryClient();
  const [syncing, setSyncing] = useState(false);
  // 동기화 전까지 이 창에서 접수된 매도 수량(종목 키별)
  const [soldByKey, setSoldByKey] = useState<ReadonlyMap<string, number>>(() => new Map());

  const heldByKey = useMemo(
    () => new Map(holdings.map((h) => [orderHoldingKey(h), h])),
    [holdings],
  );
  const stockKey = stock ? orderHoldingKey(stock) : null;
  const holding = stockKey ? heldByKey.get(stockKey) : undefined;
  const syncedQty = holding?.qty ?? 0;
  const avgPriceText = side === "SELL" ? avgPriceLabel(holding) : null;
  const pendingSold = stockKey ? (soldByKey.get(stockKey) ?? 0) : 0;
  // 소수 보유(1주 미만 포함)는 정수 주문만 낼 수 있어 내림 — "전량"이 소수를 넣어 정수 검증에 막히지 않게
  const heldQty = Math.max(0, Math.floor(syncedQty - pendingSold));
  const overseas = stock ? isOverseasMarket(stock.market) : false;

  const {
    data: price,
    isError: priceError,
    refetch: refetchPrice,
  } = useQuery({
    queryKey: QUERY_KEYS.orderStockPrice(stock?.ticker ?? "", stock?.market ?? "", account.id),
    queryFn: () =>
      stock
        ? fetchStockPrice(stock.ticker, stock.market, account.id)
        : Promise.reject(new Error("종목 없음")),
    enabled: !!stock,
    staleTime: STALE_TIME.SHORT,
  });
  // 매수할 때만 증권사 실시간 잔고를 부른다 — 이 서버가 부르지 않는 계좌(운영의 키움)는 건너뛴다
  const {
    data: balance,
    isError: balanceError,
    refetch: refetchBalance,
  } = useQuery({
    queryKey: QUERY_KEYS.orderBrokerBalance(account.id),
    queryFn: () => fetchBrokerBalance(account.id),
    enabled: side === "BUY" && !account.sync_paused,
    staleTime: STALE_TIME.SHORT,
    retry: false,
  });
  const { data: marketStatus } = useQuery({
    queryKey: QUERY_KEYS.marketStatus,
    queryFn: fetchMarketStatus,
    staleTime: STALE_TIME.MEDIUM,
  });

  // 시장 통화 기준 현재가 — 해외는 달러, 국내는 원
  const nativePrice = stock
    ? overseas
      ? (price?.price_usd ?? null)
      : (price?.price_krw ?? null)
    : null;
  const defaultLimit =
    nativePrice != null ? String(overseas ? nativePrice.toFixed(2) : Math.round(nativePrice)) : "";
  const limitRaw = limitInput ?? defaultLimit;
  const limitPrice = stock ? parseLimitPrice(limitRaw, stock.market) : null;
  const qtyNum = Number(qty);

  const unitPrice = orderType === "LIMIT" ? limitPrice : nativePrice;
  const usdRate = price?.usd_rate ?? rate;
  const estimateKrw =
    unitPrice != null && qtyNum > 0
      ? overseas
        ? usdRate
          ? unitPrice * qtyNum * usdRate
          : null
        : unitPrice * qtyNum
      : null;

  const availableNative = availableNativeAmount({
    balance: balance ?? null,
    overseas,
    krwOverseasOrder: account.krw_overseas_order,
    usdRate,
  });
  const maxQty = side === "BUY" ? maxBuyQty(availableNative, unitPrice, orderType) : null;

  // 실계좌 해외 시장가는 서버가 현재가 ±2% 지정가로 바꿔 보낸다
  const convertedMarket = overseas && orderType === "MARKET" && !usesMockTrading(account);

  const marketClosed =
    stock && marketStatus ? (overseas ? !marketStatus.us_open : !marketStatus.kr_open) : false;
  const isMock = usesMockTrading(account);

  const priceWarning = orderType === "LIMIT" ? limitPriceWarning(limitPrice, nativePrice) : null;

  const blockReason = orderBlockReason({
    side,
    stock,
    qty: qtyNum,
    heldQty,
    orderType,
    limitPrice,
    taxType: account.tax_type,
    referencePrice: nativePrice,
    isMock,
  });

  function selectStock(s: OrderStock) {
    setStock(s);
    setOrderType(defaultOrderType(s.market));
    setLimitInput(null);
    setFormError(null);
  }

  function handleSubmit(e: FormEvent) {
    e.preventDefault();
    if (blockReason) {
      setFormError(blockReason);
      return;
    }
    setFormError(null);
    setConfirming(true);
  }

  function buildOrder(): ExecutionOrderItem | null {
    if (!stock) return null;
    return {
      ticker: stock.ticker,
      name: stock.name,
      market: stock.market,
      side,
      quantity: qtyNum,
      account_id: account.id,
      order_type: orderType,
      limit_price: orderType === "LIMIT" ? limitPrice : null,
      reference_price: nativePrice,
    };
  }

  async function handleConfirm() {
    const built = buildOrder();
    setConfirming(false);
    if (!built) return;
    const res = await order.submit(built);
    if (res && stockKey) {
      const sold = acceptedSellQty(res, stockKey);
      if (sold > 0) {
        setSoldByKey((prev) => new Map(prev).set(stockKey, (prev.get(stockKey) ?? 0) + sold));
      }
    }
  }

  async function handleSync() {
    if (account.sync_paused) {
      toast(SYNC_PAUSED_MESSAGE);
      return;
    }
    setSyncing(true);
    try {
      await syncAccount(account.id);
      await invalidateSyncData(queryClient);
      // 동기화한 보유 수량이 접수된 매도를 이미 반영한다
      setSoldByKey(new Map());
      void refetchBalance();
      toast("계좌를 갱신했어요", "success");
    } catch (e) {
      toast(extractErrorMessage(e, "계좌 동기화에 실패했습니다"), "error");
    } finally {
      setSyncing(false);
    }
  }

  function startNewOrder() {
    order.reset();
    // 방금 주문이 주문가능 금액을 바꿨다
    if (side === "BUY" && !account.sync_paused) void refetchBalance();
    setQty("");
    setLimitInput(null);
    if (!locked) setStock(null);
  }

  const sideLabel = side === "BUY" ? "매수" : "매도";
  const confirmMessage = stock
    ? orderConfirmMessage({
        accountName: account.name,
        isMock,
        stock,
        side,
        qty: qtyNum,
        orderType,
        limitPrice,
        convertedMarket,
        estimateKrw,
        overseasUnitPrice: overseas ? unitPrice : null,
        priceWarning,
      })
    : "";

  return (
    <Modal title={`${account.name} 주문`} onClose={onClose} size="md">
      <ModalBody>
        {order.results ? (
          <DirectOrderResult
            results={order.results}
            historyUrl={HISTORY_URL}
            syncing={syncing}
            onSync={() => void handleSync()}
            onClose={onClose}
          />
        ) : (
          <form id={formId} onSubmit={handleSubmit} className="space-y-4">
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <span
                className={`px-2 py-0.5 rounded-sm border ${
                  isMock
                    ? "bg-yellow-100 text-yellow-700 border-yellow-300 dark:bg-yellow-900/40 dark:text-yellow-400 dark:border-yellow-700/50"
                    : "bg-red-50 text-red-700 border-red-200 dark:bg-red-950 dark:text-red-400 dark:border-red-900"
                }`}
              >
                {isMock ? "모의투자" : "실계좌"}
              </span>
              <span className="text-gray-500 dark:text-gray-400">
                주문은 즉시 증권사로 전송됩니다.
              </span>
            </div>

            <SegmentedControl
              options={SIDE_OPTIONS}
              value={side}
              onChange={(next) => {
                setSide(next);
                setFormError(null);
              }}
              ariaLabel="매수·매도 선택"
              stretch
            />

            <DirectOrderStockField
              stock={stock}
              locked={locked}
              onSelect={selectStock}
              onClear={() => {
                setStock(null);
                setLimitInput(null);
              }}
              nativePrice={nativePrice}
              priceError={priceError}
              onRetryPrice={() => void refetchPrice()}
              avgPriceText={avgPriceText}
              heldQty={heldQty}
              pendingSold={pendingSold}
            />

            {marketClosed && (
              <p
                role="status"
                className="rounded-lg bg-amber-50 dark:bg-amber-950 px-3 py-2 text-xs text-amber-700 dark:text-amber-400"
              >
                지금은 {overseas ? "미국" : "국내"} 정규장 시간이 아닙니다. 장 밖 주문은 증권사 처리
                방식에 따라 거부되거나 다음 장에 접수될 수 있어요.
              </p>
            )}

            <SegmentedControl
              options={TYPE_OPTIONS}
              value={orderType}
              onChange={setOrderType}
              ariaLabel="주문 방식"
              stretch
            />
            {overseas && orderType === "MARKET" && (
              <p className="text-xs text-amber-700 dark:text-amber-400">
                {convertedMarket
                  ? `실계좌 해외 시장가는 현재가보다 ${OVERSEAS_MARKET_LIMIT_BUFFER_PCT}% ${
                      side === "BUY" ? "높은" : "낮은"
                    } 지정가로 주문돼요. 원하는 가격이 있으면 지정가를 고르세요.`
                  : "해외 시장가는 증권사에 따라 체결 가격이 크게 벗어나거나 거부될 수 있어 지정가를 권장합니다."}
              </p>
            )}

            <div className="grid grid-cols-2 gap-3">
              <div>
                <label htmlFor={qtyId} className={FORM_LABEL}>
                  수량 (주)
                </label>
                <div className="flex gap-1.5">
                  <input
                    id={qtyId}
                    type="number"
                    inputMode="numeric"
                    min="1"
                    step="1"
                    value={qty}
                    onChange={(e) => setQty(e.target.value)}
                    className={`${INPUT_SM} w-full min-w-0`}
                  />
                  {side === "BUY" && maxQty != null && maxQty > 0 && (
                    <button
                      type="button"
                      onClick={() => setQty(String(maxQty))}
                      className={`${TOUCH_TARGET_COMPACT_MOBILE_ONLY} shrink-0 px-2 text-xs border border-gray-200 dark:border-gray-700 rounded-lg text-gray-600 dark:text-gray-300`}
                    >
                      최대
                    </button>
                  )}
                  {side === "SELL" && heldQty > 0 && (
                    <button
                      type="button"
                      onClick={() => setQty(String(heldQty))}
                      className={`${TOUCH_TARGET_COMPACT_MOBILE_ONLY} shrink-0 px-2 text-xs border border-gray-200 dark:border-gray-700 rounded-lg text-gray-600 dark:text-gray-300`}
                    >
                      전량
                    </button>
                  )}
                </div>
                {side === "BUY" && stock && (
                  <p className="mt-1 text-xs text-gray-500 dark:text-gray-400 tabular-nums">
                    {account.sync_paused
                      ? "주문가능 금액은 이 서버에서 조회하지 않아요"
                      : balanceError
                        ? "주문가능 금액을 불러오지 못했어요"
                        : !balance
                          ? "주문가능 금액 조회 중…"
                          : availableNative == null
                            ? "달러 예수금을 확인하지 못했어요"
                            : `주문가능 ${overseas ? fmtUsd(availableNative) : fmtKrw(availableNative)}${
                                maxQty != null
                                  ? ` · 최대 약 ${maxQty.toLocaleString("ko-KR")}주`
                                  : ""
                              }`}
                  </p>
                )}
              </div>
              {orderType === "LIMIT" && (
                <div>
                  <label htmlFor={priceId} className={FORM_LABEL}>
                    지정가 ({overseas ? "USD" : "원"})
                  </label>
                  <input
                    id={priceId}
                    type="number"
                    inputMode="decimal"
                    min="0"
                    step={overseas ? "0.01" : "1"}
                    value={limitRaw}
                    onChange={(e) => setLimitInput(e.target.value)}
                    className={`${INPUT_SM} w-full`}
                  />
                  {priceWarning && (
                    <p role="status" className="mt-1 text-xs text-amber-700 dark:text-amber-400">
                      {priceWarning}
                    </p>
                  )}
                  {!overseas && (
                    <p className="mt-1 text-xs text-gray-400 dark:text-gray-500">
                      호가 단위에 맞게 보정돼 주문됩니다
                    </p>
                  )}
                </div>
              )}
            </div>

            <p className="text-sm text-gray-700 dark:text-gray-300 tabular-nums">
              예상 금액{" "}
              <span className="font-semibold">
                {estimateKrw != null ? fmtKrw(estimateKrw) : "—"}
              </span>
              {overseas && unitPrice != null && qtyNum > 0 && (
                <span className="ml-1 text-xs text-gray-400 dark:text-gray-500">
                  ({fmtUsdPrice(unitPrice * qtyNum)})
                </span>
              )}
              {orderType === "MARKET" && (
                <span className="block text-xs text-gray-400 dark:text-gray-500">
                  시장가는 현재가 기준 추정이며 실제 체결가와 다를 수 있어요
                </span>
              )}
            </p>

            {(formError || order.error) && (
              <p role="alert" className="text-sm text-red-600 dark:text-red-400">
                {formError ?? order.error}
              </p>
            )}
            {order.uncertain && (
              <div className="rounded-lg bg-amber-50 dark:bg-amber-950 px-3 py-2 text-xs text-amber-700 dark:text-amber-400 space-y-2">
                <p>
                  같은 주문이 두 번 나가지 않도록 이 계좌 주문을 잠시 막았어요.{" "}
                  <Link to={HISTORY_URL} onClick={onClose} className="underline">
                    이력 확인
                  </Link>
                </p>
                <button
                  type="button"
                  onClick={order.acknowledgeUncertain}
                  className={`${TOUCH_TARGET_COMPACT_MOBILE_ONLY} px-2 rounded-lg border border-amber-300 dark:border-amber-700`}
                >
                  확인했어요 — 다시 주문하기
                </button>
              </div>
            )}
          </form>
        )}
      </ModalBody>
      <ModalFooter>
        {order.results ? (
          <>
            <button
              type="button"
              onClick={startNewOrder}
              className={`${TOUCH_TARGET_MIN} flex-1 px-5 py-2 rounded-lg text-sm font-medium border border-gray-200 dark:border-gray-700 text-gray-700 dark:text-gray-300`}
            >
              새 주문
            </button>
            <button
              type="button"
              onClick={onClose}
              className={`${TOUCH_TARGET_MIN} flex-1 bg-blue-600 text-white px-5 py-2 rounded-lg text-sm font-medium hover:bg-blue-700 transition-colors`}
            >
              닫기
            </button>
          </>
        ) : (
          <button
            type="submit"
            form={formId}
            disabled={order.isPending || order.uncertain}
            className={`${TOUCH_TARGET_MIN} flex-1 px-5 py-2 rounded-lg text-sm font-medium text-white disabled:opacity-50 transition-colors ${
              side === "BUY" ? "bg-red-600 hover:bg-red-700" : "bg-blue-600 hover:bg-blue-700"
            }`}
          >
            {order.isPending ? "주문 중..." : `${sideLabel} 주문`}
          </button>
        )}
      </ModalFooter>
      {confirming && (
        <ConfirmModal
          message={confirmMessage}
          confirmLabel={`${sideLabel} 주문`}
          onConfirm={() => void handleConfirm()}
          onCancel={() => setConfirming(false)}
          confirmDisabled={order.isPending}
        />
      )}
    </Modal>
  );
}
