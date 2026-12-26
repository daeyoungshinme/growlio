import { useId, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Pencil, Trash2 } from "lucide-react";
import Modal, { ModalBody, ModalFooter } from "@/components/common/Modal";
import ConfirmModal from "@/components/common/ConfirmModal";
import { updateAccount, updateTradeFeeRate, type AssetAccount } from "@/api/assets";
import {
  confirmEstimates,
  createTrade,
  deleteTrade,
  fetchAllTrades,
  updateTrade,
  type PeriodTrade,
  type EstimateConfirmItem,
  type TradeCreate,
  type TradeRecord,
  type TradeSide,
  type TradeUpdate,
} from "@/api/trades";
import { tradeSchema } from "@/schemas/trade";
import { useAccountPositionsQuery } from "@/hooks/useAccountPositions";
import { useExchangeRate } from "@/hooks/useExchangeRate";
import { useSellTaxRate } from "@/hooks/useSellTaxRate";
import { useTradeDateUsdRate } from "@/hooks/useTradeDateUsdRate";
import { QUERY_KEYS } from "@/constants/queryKeys";
import { FORM_LABEL, INPUT_SM } from "@/constants/inputStyles";
import { TOUCH_TARGET_MIN } from "@/constants/uiSizes";
import {
  invalidateAccountData,
  invalidateTradeData,
  invalidateTradeFeeRateData,
} from "@/utils/queryInvalidation";
import {
  asksTradeDepositReflect,
  tradeCashChange,
  tradeCashUsdChange,
  type TradeCashInput,
} from "@/utils/tradeCash";
import { convertUsdToKrw, fmtFxRate, fmtKrwPrice, fmtUsdPrice, localToday } from "@/utils/format";
import { extractErrorMessage } from "@/utils/error";
import { toConfirmItem } from "@/utils/periodTrades";
import { calcSellTax, calcTradeFee, savedTradeFeePct, tradeFeeRegion } from "@/utils/tradeFee";
import {
  autoTradeFee,
  feeRateChange,
  initialFeeDraft,
  initialTradePrice,
  isOverseasTradeMarket,
  isSameTradeStock,
  krwToUsdPrice,
  parseFeePct,
  recordEditPrice,
  toTradeRecord,
  type FeeRateChange,
} from "@/utils/tradeForm";
import { toast } from "@/utils/toast";
import SegmentedControl from "@/components/common/SegmentedControl";
import DepositReflectPrompt from "./DepositReflectPrompt";
import TradeFeeField from "./tradeHistory/TradeFeeField";
import TradeStockField, { type TradeStock } from "./tradeHistory/TradeStockField";

export interface TradePrefill {
  account_id: string;
  ticker: string;
  market: string;
  name: string;
}

interface Props {
  accounts: AssetAccount[];
  prefill?: TradePrefill | null;
  /** 새 기록의 기본 구분 — 매도 내역에서 열면 매도 */
  defaultSide?: TradeSide;
  /** 목록에서 고른 거래 — 추정이면 값을 고쳐 확정하고, 기록이면 바로 수정 모드로 연다 */
  trade?: PeriodTrade | null;
  onClose: () => void;
}

/** 저장한 매매를 예수금에 반영할지 묻는 값 — 금액은 `currency` 단위 절댓값 */
interface CashPrompt {
  accountId: string;
  currency: "KRW" | "USD";
  amount: number;
  txType: "DEPOSIT" | "WITHDRAWAL";
}

const SIDE_OPTIONS: { value: TradeSide; label: string }[] = [
  { value: "BUY", label: "매수" },
  { value: "SELL", label: "매도" },
];

export default function TradeFormModal({
  accounts,
  prefill: prefillProp,
  defaultSide = "BUY",
  trade,
  onClose,
}: Props) {
  const prefill: TradePrefill | null | undefined = trade ?? prefillProp;
  const estimate = trade && !trade.trade_id ? trade : null;
  const initialRecord = toTradeRecord(trade);
  const formId = useId();
  const qc = useQueryClient();
  const rate = useExchangeRate();
  const [accountId, setAccountId] = useState(prefill?.account_id ?? accounts[0]?.id ?? "");
  const [side, setSide] = useState<TradeSide>(trade?.side ?? defaultSide);
  const [stock, setStock] = useState<TradeStock | null>(
    prefill ? { ticker: prefill.ticker, market: prefill.market, name: prefill.name } : null,
  );
  const [qty, setQty] = useState(trade ? String(trade.qty) : "");
  const initialEditPrice = initialRecord ? recordEditPrice(initialRecord) : null;
  const [price, setPrice] = useState(initialEditPrice?.price ?? initialTradePrice(trade));
  // 달러 단가가 없는 옛 해외 기록의 저장된 원화 단가 — 단가 칸을 건드리기 전까지는 이 값을 그대로 저장한다
  const [legacyKrw, setLegacyKrw] = useState<number | null>(initialEditPrice?.legacyKrw ?? null);
  const [feeDraft, setFeeDraft] = useState(initialFeeDraft(trade));
  // 고친 요율. null이면 계좌에 저장된 요율을 쓴다
  const [feePctDraft, setFeePctDraft] = useState<string | null>(null);
  // 거래세 포함을 직접 바꾼 값. null이면 종목 기본값(주식은 포함, ETF·ETN은 제외)
  const [taxDraft, setTaxDraft] = useState<boolean | null>(null);
  const [tradeDate, setTradeDate] = useState(trade?.trade_date ?? localToday());
  const [notes, setNotes] = useState(trade?.notes ?? "");
  const [error, setError] = useState<string | null>(null);
  // 기존 기록 수정 중이면 그 기록 — 해외는 달러로 적은 단가 그대로 다시 연다(plans/266)
  const [editing, setEditing] = useState<TradeRecord | null>(initialRecord);
  // 휴지통이 수정 아이콘 바로 옆이라 오탭이 잦다 — 매매 기록은 확인 후 삭제
  const [pendingDelete, setPendingDelete] = useState<TradeRecord | null>(null);
  // 저장한 매매를 예수금에 반영할지 — 수기 계좌만 묻는다
  const [cashPrompt, setCashPrompt] = useState<CashPrompt | null>(null);
  // 한 건만 고치거나 확정하러 연 창이면 답한 뒤 닫는다
  const [closeAfterPrompt, setCloseAfterPrompt] = useState(false);
  // 매수 → 매도로 바꿀 때 고른 종목이 보유 종목인지 바로 가리도록 구분과 무관하게 받아 둔다
  const holdings = useAccountPositionsQuery(accountId, !prefill);

  const overseas = stock ? isOverseasTradeMarket(stock.market) : false;
  // 추정은 채운 단가의 통화를 따른다. 기록은 새로 적든 고치든 해외면 달러
  const priceInUsd = estimate
    ? estimate.price_usd != null || (estimate.price_estimated && overseas)
    : overseas;
  // 해외 단가는 거래일 환율(지난 날짜면 그날 종가)로 원화 환산한다 (plans/156)
  const tradeFx = useTradeDateUsdRate(tradeDate, priceInUsd, rate);

  const legacyUsd = legacyKrw != null ? krwToUsdPrice(legacyKrw, tradeFx.rate) : null;
  // 단가 칸에 보이는 값 — 옛 기록은 저장된 원화를 거래일 환율로 나눈 달러
  const priceInput = legacyKrw != null ? (legacyUsd != null ? String(legacyUsd) : "") : price;
  const priceKrw =
    legacyKrw ?? (priceInUsd ? convertUsdToKrw(Number(price), tradeFx.rate) : Number(price));
  // 함께 저장할 달러 단가 원본 — 원화로 적은 단가면 없다
  const priceUsd = priceInUsd && priceInput !== "" ? Number(priceInput) : null;
  const changePrice = (v: string) => {
    setLegacyKrw(null);
    setPrice(v);
  };
  const reflectable = asksTradeDepositReflect(accounts.find((a) => a.id === accountId));
  // 해외 매매는 달러 예수금에 반영한다 — 원화 단가를 만든 거래일 환율로 되돌려야 원래 달러 금액이 된다
  // (원화로 저장된 기록을 고칠 때도 같은 환율). tradeFx와 같은 쿼리라 따로 요청하지 않는다
  const cashFx = useTradeDateUsdRate(tradeDate, overseas && reflectable, rate);
  // 고치는 기록의 원래 거래일 환율 — 수정 전 금액은 그 환율로 달러로 되돌린다(거래일이 같으면 같은 쿼리)
  const previousCashFx = useTradeDateUsdRate(
    editing?.trade_date ?? tradeDate,
    overseas && reflectable && !!editing,
    rate,
  );

  const buildCashPrompt = (
    previous: TradeCashInput | null,
    next: TradeCashInput,
  ): CashPrompt | null => {
    if (!reflectable) return null;
    const amount = overseas
      ? tradeCashUsdChange(previous, previousCashFx.rate, next, cashFx.rate)
      : tradeCashChange(previous, next);
    if (!amount) return null;
    return {
      accountId,
      currency: overseas ? "USD" : "KRW",
      amount: Math.abs(amount),
      txType: amount < 0 ? "WITHDRAWAL" : "DEPOSIT",
    };
  };

  // 한 건을 고치러 연 창은 저장하면 할 일이 끝난다 — 물을 게 남았으면 답할 때까지 둔다
  const finishSingle = (prompt: CashPrompt | null) => {
    if (!prompt) {
      onClose();
      return;
    }
    setCashPrompt(prompt);
    setCloseAfterPrompt(true);
  };

  const answerCashPrompt = (next: number | null) => {
    const p = cashPrompt;
    setCashPrompt(null);
    if (p && next !== null) {
      void updateAccount(
        p.accountId,
        p.currency === "USD" ? { deposit_usd: next } : { deposit_krw: next },
      )
        .then(() => void invalidateAccountData(qc))
        .catch((e) => toast(extractErrorMessage(e, "예수금 반영에 실패했습니다"), "error"));
    }
    if (closeAfterPrompt) onClose();
  };
  const promptAccount = cashPrompt ? accounts.find((a) => a.id === cashPrompt.accountId) : null;

  const feeRegion = stock ? tradeFeeRegion(stock.market) : null;
  const savedFeePct = feeRegion
    ? savedTradeFeePct(
        accounts.find((a) => a.id === accountId),
        feeRegion,
      )
    : null;
  const feePct = feePctDraft ?? (savedFeePct != null ? String(savedFeePct) : "");
  const taxRate = useSellTaxRate(stock, tradeDate, side === "SELL" && feeRegion === "DOMESTIC");
  const taxIncluded = taxDraft ?? taxRate.taxable;
  const commission = calcTradeFee(Number(qty), priceKrw, feePct === "" ? null : Number(feePct));
  // 0이면 거래세가 없는 거래 — 요율도 없을 때 "0원"으로 채우지 않는다
  const sellTax = taxIncluded ? calcSellTax(Number(qty), priceKrw, taxRate.rateBp) || null : null;
  const taxKnown = taxRate.status === "ready" || taxRate.status === "off";
  const autoFee = autoTradeFee(commission, sellTax, taxKnown);
  const fee = feeDraft ?? (autoFee != null ? String(autoFee) : "");

  const { data: records = [] } = useQuery<TradeRecord[]>({
    queryKey: QUERY_KEYS.tradesFor(accountId, stock?.ticker ?? "", stock?.market ?? ""),
    // 시장으로 거르면 같은 종목을 다른 시장 이름으로 적은 기록이 빠진다
    queryFn: () => fetchAllTrades({ account_id: accountId, ticker: stock?.ticker }),
    select: (rows) => rows.filter((r) => !!stock && isSameTradeStock(r, stock)),
    enabled: !!accountId && !!stock && !trade,
  });

  const feeRateMut = useMutation({
    mutationFn: (c: FeeRateChange) => updateTradeFeeRate(c.accountId, c.region, c.pct),
    onSuccess: () => void invalidateTradeFeeRateData(qc),
    onError: (e) =>
      toast(
        extractErrorMessage(e, "매매 기록은 저장했지만 수수료율을 저장하지 못했습니다"),
        "error",
      ),
  });
  const saveFeeRate = (change: FeeRateChange | null) => {
    if (change) feeRateMut.mutate(change);
  };

  const createMut = useMutation({
    mutationFn: ({
      data,
    }: {
      data: TradeCreate;
      feeRate: FeeRateChange | null;
      cash: CashPrompt | null;
    }) => createTrade(data),
    onSuccess: (_, { feeRate, cash }) => {
      saveFeeRate(feeRate);
      void invalidateTradeData(qc);
      toast("매매 기록을 저장했습니다", "success");
      setCashPrompt(cash);
      setQty("");
      changePrice("");
      setFeeDraft(null);
      setNotes("");
    },
    onError: (e) => setError(extractErrorMessage(e, "저장에 실패했습니다")),
  });

  const resetFields = () => {
    setQty("");
    changePrice("");
    setFeeDraft(null);
    setNotes("");
    setSide(defaultSide);
    setTradeDate(localToday());
  };

  const startEdit = (r: TradeRecord) => {
    setEditing(r);
    setTaxDraft(null);
    setError(null);
    setSide(r.side);
    setQty(String(r.qty));
    const p = recordEditPrice(r);
    setPrice(p.price);
    setLegacyKrw(p.legacyKrw);
    setFeeDraft(r.fee != null ? String(r.fee) : "");
    setTradeDate(r.trade_date);
    setNotes(r.notes ?? "");
  };

  const cancelEdit = () => {
    setEditing(null);
    // 기록을 고치며 바꾼 요율·거래세 포함이 새 기록에 남지 않게 한다
    setFeePctDraft(null);
    setTaxDraft(null);
    resetFields();
  };

  const changeStock = (next: TradeStock | null) => {
    // 수정 중 종목을 바꾸면 옛 기록을 덮어쓰게 된다 — 수정 모드를 끝내고 새 기록으로 입력
    if (editing) setEditing(null);
    // 다른 종목에 적던 수량·단가가 남지 않게 비운다. 구분은 보이던 대로 둔다
    if (stock) {
      setQty("");
      changePrice("");
      setFeeDraft(null);
      setNotes("");
      setTradeDate(localToday());
    }
    // 국내 ↔ 해외가 바뀌면 고치던 요율은 다른 요율이다
    if (next && stock && tradeFeeRegion(next.market) !== tradeFeeRegion(stock.market)) {
      setFeePctDraft(null);
    }
    if (!next) setFeePctDraft(null);
    setTaxDraft(null);
    setStock(next);
  };

  const changeAccount = (id: string) => {
    // 수정 중 계좌를 바꾸면 목록은 새 계좌인데 "기록 수정"은 옛 계좌의 기록을 고친다 —
    // 종목 변경과 같이 수정 모드를 끝낸다(plans/118 C4)
    const nextSide = editing ? defaultSide : side;
    if (editing) cancelEdit();
    // 매도는 계좌의 보유 종목에서 고르므로 옛 계좌의 종목을 남기지 않는다
    if (nextSide === "SELL" && stock) changeStock(null);
    setFeePctDraft(null);
    setTaxDraft(null);
    setAccountId(id);
  };

  const changeSide = (next: TradeSide) => {
    if (next === "SELL" && side !== "SELL" && stock && !prefill && !editing) {
      const held = holdings.data?.positions.find((p) => p.qty > 0 && isSameTradeStock(p, stock));
      if (held) setStock({ ticker: held.ticker, market: held.market, name: held.name });
      else changeStock(null);
    }
    setTaxDraft(null);
    setSide(next);
  };

  const updateMut = useMutation({
    mutationFn: ({
      id,
      data,
    }: {
      id: string;
      data: TradeUpdate;
      feeRate: FeeRateChange | null;
      cash: CashPrompt | null;
    }) => updateTrade(id, data),
    onSuccess: (_, { feeRate, cash }) => {
      saveFeeRate(feeRate);
      void invalidateTradeData(qc);
      toast("매매 기록을 수정했습니다", "success");
      // 목록에서 이 기록을 고치러 연 창이면 할 일이 끝났다
      if (initialRecord) finishSingle(cash);
      else {
        cancelEdit();
        setCashPrompt(cash);
      }
    },
    onError: (e) => setError(extractErrorMessage(e, "수정에 실패했습니다")),
  });

  const confirmMut = useMutation({
    mutationFn: ({
      items,
    }: {
      items: EstimateConfirmItem[];
      feeRate: FeeRateChange | null;
      cash: CashPrompt | null;
    }) => confirmEstimates(items),
    onSuccess: ({ created }, { feeRate, cash }) => {
      if (created) saveFeeRate(feeRate);
      void invalidateTradeData(qc);
      if (created) toast("매매 기록으로 확정했습니다", "success");
      else toast("이미 확정했거나 바뀐 추정입니다. 목록을 다시 확인해주세요", "error");
      // 확정되지 않았으면 예수금에 반영할 매매도 없다
      finishSingle(created ? cash : null);
    },
    onError: (e) => setError(extractErrorMessage(e, "확정에 실패했습니다")),
  });
  const isSaving = createMut.isPending || updateMut.isPending || confirmMut.isPending;

  const deleteMut = useMutation({
    mutationFn: deleteTrade,
    onSuccess: () => void invalidateTradeData(qc),
    onError: (e) => toast(extractErrorMessage(e, "삭제에 실패했습니다"), "error"),
  });

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    if (priceInUsd && tradeFx.loading) {
      setError("거래일 환율을 불러오는 중입니다. 잠시 후 다시 저장해주세요");
      return;
    }
    if (priceInUsd && !tradeFx.rate) {
      setError("환율 정보를 불러오지 못해 해외 종목 단가를 원화로 환산할 수 없습니다");
      return;
    }
    const parsedPct = parseFeePct(feePct);
    if (!parsedPct.ok) {
      setError(parsedPct.error);
      return;
    }
    const feeRate = feeRateChange({
      accountId,
      region: feeRegion,
      feePctDraft,
      pct: parsedPct.pct,
      savedPct: savedFeePct,
    });
    const parsed = tradeSchema.safeParse({
      account_id: accountId,
      side,
      ticker: stock?.ticker ?? "",
      market: stock?.market ?? "",
      qty: qty === "" ? undefined : Number(qty),
      price_krw: priceInput === "" ? undefined : priceKrw,
      fee: fee === "" ? undefined : Number(fee),
      trade_date: tradeDate,
      notes: notes || undefined,
    });
    if (!parsed.success) {
      setError(parsed.error.issues[0]?.message ?? "입력값을 확인해주세요");
      return;
    }
    if (feeDraft === null && taxRate.status === "loading") {
      setError("증권거래세율을 불러오는 중입니다. 잠시 후 다시 저장해주세요");
      return;
    }
    if (estimate) {
      const { qty: q, price_krw, fee: f, trade_date, notes: n } = parsed.data;
      // 비운 수수료는 null로 — 빼고 보내면 서버가 계좌 요율로 다시 채운다
      const item = {
        ...toConfirmItem(estimate),
        qty: q,
        price_krw,
        price_usd: priceUsd ?? undefined,
        trade_date,
        notes: n,
      };
      const cash = buildCashPrompt(null, { side, qty: q, price_krw, fee: f });
      confirmMut.mutate({ items: [{ ...item, fee: f ?? null }], feeRate, cash });
      return;
    }
    if (editing) {
      const { side: s2, qty: q, price_krw, fee: f, trade_date, notes: n } = parsed.data;
      updateMut.mutate({
        id: editing.id,
        // 비운 수수료·메모는 null로 보내야 기존 값이 지워진다(undefined면 JSON에서 빠져 유지됨)
        data: {
          side: s2,
          qty: q,
          price_krw,
          price_usd: priceUsd,
          fee: f ?? null,
          trade_date,
          notes: n ?? null,
        },
        feeRate,
        cash: buildCashPrompt(editing, { side: s2, qty: q, price_krw, fee: f }),
      });
      return;
    }
    createMut.mutate({
      data: { ...parsed.data, price_usd: priceUsd ?? undefined, name: stock?.name ?? "" },
      feeRate,
      cash: buildCashPrompt(null, parsed.data),
    });
  };

  return (
    <Modal title={estimate ? "추정 매매 확정" : "매매 기록"} onClose={onClose} size="md">
      <ModalBody>
        <form id={formId} onSubmit={handleSubmit} className="space-y-4">
          <p className="text-xs text-gray-500 dark:text-gray-400">
            {estimate
              ? "보유 수량·평단 변화로 계산한 값을 채워 두었어요. 증권사 체결내역과 맞게 고친 뒤 확정하세요. "
              : "기록한 수량은 스냅샷 추정 대신 이 기록으로 기간별 매수·매도와 수익률을 계산합니다. "}
            보유 종목 수량은 바뀌지 않습니다.
          </p>

          <div>
            <label htmlFor="trade-account" className={FORM_LABEL}>
              계좌
            </label>
            <select
              id="trade-account"
              value={accountId}
              onChange={(e) => changeAccount(e.target.value)}
              disabled={!!prefill}
              className={`${INPUT_SM} w-full`}
            >
              {accounts.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.name}
                </option>
              ))}
            </select>
          </div>

          {estimate ? (
            <p className="text-sm font-medium text-gray-900 dark:text-gray-50">
              {side === "BUY" ? "매수" : "매도"}
            </p>
          ) : (
            <SegmentedControl
              options={SIDE_OPTIONS}
              value={side}
              onChange={changeSide}
              ariaLabel="매매 구분"
              stretch
            />
          )}

          <TradeStockField
            // 계좌·구분이 바뀌면 전체 검색을 접고 보유 종목 목록부터 다시 보인다
            key={`${accountId}-${side}`}
            stock={stock}
            onChange={changeStock}
            locked={!!prefill}
            fromHoldings={side === "SELL"}
            holdings={holdings.data?.positions}
            holdingsFailed={holdings.isError && !holdings.isFetching}
            onRetryHoldings={() => void holdings.refetch()}
          />

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label htmlFor="trade-qty" className={FORM_LABEL}>
                수량
              </label>
              <input
                id="trade-qty"
                type="number"
                inputMode="decimal"
                min="0"
                step="any"
                value={qty}
                onChange={(e) => setQty(e.target.value)}
                className={`${INPUT_SM} w-full`}
              />
            </div>
            <div>
              <label htmlFor="trade-price" className={FORM_LABEL}>
                단가 ({priceInUsd ? "USD" : "원"})
              </label>
              <input
                id="trade-price"
                type="number"
                inputMode="decimal"
                min="0"
                step="any"
                value={priceInput}
                onChange={(e) => changePrice(e.target.value)}
                className={`${INPUT_SM} w-full`}
              />
              {legacyKrw != null ? (
                // 달러 단가를 남기기 전에 적은 기록 — 고치지 않으면 원화 단가는 그대로다
                <p className="mt-1 text-xs text-gray-400 dark:text-gray-500">
                  {`저장된 ${fmtKrwPrice(legacyKrw)}을 ${tradeFx.basis}${tradeFx.rate ? ` ${fmtFxRate(tradeFx.rate)}` : ""}로 나눈 값`}
                </p>
              ) : (
                priceInUsd &&
                price !== "" && (
                  <p className="mt-1 text-xs text-gray-400 dark:text-gray-500">
                    {tradeFx.rate
                      ? `≈ ${fmtKrwPrice(priceKrw)} (${tradeFx.basis} ${fmtFxRate(tradeFx.rate)})`
                      : tradeFx.basis}
                  </p>
                )
              )}
            </div>
            <div className="col-span-2">
              <label htmlFor="trade-date" className={FORM_LABEL}>
                거래일
              </label>
              <input
                id="trade-date"
                type="date"
                value={tradeDate}
                max={localToday()}
                onChange={(e) => setTradeDate(e.target.value)}
                className={`${INPUT_SM} w-full`}
              />
            </div>
            <TradeFeeField
              region={feeRegion}
              qty={Number(qty)}
              priceKrw={priceKrw}
              ratePct={feePct}
              onRateChange={(v) => {
                setFeePctDraft(v);
                setFeeDraft(null);
              }}
              onRateFit={setFeePctDraft}
              taxRate={taxRate}
              taxIncluded={taxIncluded}
              onTaxIncludedChange={(v) => {
                setTaxDraft(v);
                setFeeDraft(null);
              }}
              fee={fee}
              autoFee={autoFee}
              onFeeChange={setFeeDraft}
              onRecalculate={() => setFeeDraft(null)}
            />
          </div>

          <div>
            <label htmlFor="trade-notes" className={FORM_LABEL}>
              메모 (선택)
            </label>
            <input
              id="trade-notes"
              value={notes}
              maxLength={500}
              onChange={(e) => setNotes(e.target.value)}
              className={`${INPUT_SM} w-full`}
            />
          </div>

          {error && (
            <p role="alert" className="text-sm text-red-600 dark:text-red-400">
              {error}
            </p>
          )}
        </form>

        {stock && !trade && records.length > 0 && (
          <div className="mt-5">
            <h3 className="text-sm font-medium text-gray-700 dark:text-gray-300 mb-2">
              이 종목의 기록
            </h3>
            <ul className="divide-y divide-gray-100 dark:divide-gray-700">
              {records.map((r) => (
                <li key={r.id} className="flex items-center justify-between gap-2 py-2">
                  <div className="min-w-0 text-sm">
                    <span
                      className={
                        r.side === "BUY"
                          ? "font-medium text-gray-900 dark:text-gray-50"
                          : "font-medium text-gray-500 dark:text-gray-400"
                      }
                    >
                      {r.side === "BUY" ? "매수" : "매도"}
                    </span>{" "}
                    <span className="text-gray-600 dark:text-gray-300">
                      {r.qty.toLocaleString("ko-KR")}주 ×{" "}
                      {r.price_usd != null ? fmtUsdPrice(r.price_usd) : fmtKrwPrice(r.price_krw)}
                    </span>
                    <p className="text-xs text-gray-400 dark:text-gray-500">{r.trade_date}</p>
                  </div>
                  <div className="flex items-center shrink-0">
                    <button
                      type="button"
                      onClick={() => startEdit(r)}
                      aria-label={`${r.trade_date} 기록 수정`}
                      aria-pressed={editing?.id === r.id}
                      className={`${TOUCH_TARGET_MIN} p-1.5 text-gray-400 hover:text-blue-600 hover:bg-blue-50 dark:hover:bg-blue-950 rounded-lg transition-colors`}
                    >
                      <Pencil size={14} />
                    </button>
                    <button
                      type="button"
                      onClick={() => setPendingDelete(r)}
                      disabled={deleteMut.isPending}
                      aria-label={`${r.trade_date} 기록 삭제`}
                      className={`${TOUCH_TARGET_MIN} p-1.5 text-gray-400 hover:text-red-600 hover:bg-red-50 dark:hover:bg-red-950 rounded-lg transition-colors`}
                    >
                      <Trash2 size={14} />
                    </button>
                  </div>
                </li>
              ))}
            </ul>
          </div>
        )}
      </ModalBody>
      {cashPrompt && (
        // 본문 스크롤 밖 — 하단 저장 버튼을 누른 자리에서 바로 보인다
        <DepositReflectPrompt
          deposit={
            (cashPrompt.currency === "USD"
              ? promptAccount?.deposit_usd
              : promptAccount?.deposit_krw) ?? 0
          }
          amount={cashPrompt.amount}
          txType={cashPrompt.txType}
          currency={cashPrompt.currency}
          className="shrink-0 mx-6 mb-3 rounded-lg p-3"
          onApply={(next) => answerCashPrompt(next)}
          onSkip={() => answerCashPrompt(null)}
        />
      )}
      {!closeAfterPrompt && (
        <ModalFooter>
          {editing && !initialRecord && (
            <button
              type="button"
              onClick={cancelEdit}
              className={`${TOUCH_TARGET_MIN} flex-1 px-5 py-2 rounded-lg text-sm font-medium border border-gray-200 dark:border-gray-700 text-gray-700 dark:text-gray-300`}
            >
              수정 취소
            </button>
          )}
          <button
            type="submit"
            form={formId}
            disabled={isSaving}
            className={`${TOUCH_TARGET_MIN} flex-1 bg-blue-600 text-white px-5 py-2 rounded-lg text-sm font-medium hover:bg-blue-700 disabled:opacity-50 transition-colors`}
          >
            {isSaving ? "저장 중..." : estimate ? "확정" : editing ? "기록 수정" : "기록 추가"}
          </button>
        </ModalFooter>
      )}
      {pendingDelete && (
        <ConfirmModal
          message={`${pendingDelete.trade_date} ${pendingDelete.name} ${pendingDelete.side === "BUY" ? "매수" : "매도"} ${pendingDelete.qty.toLocaleString("ko-KR")}주 기록을 삭제할까요? 삭제하면 되돌릴 수 없어요.`}
          confirmLabel="삭제"
          onConfirm={() => {
            if (editing?.id === pendingDelete.id) cancelEdit();
            deleteMut.mutate(pendingDelete.id);
            setPendingDelete(null);
          }}
          onCancel={() => setPendingDelete(null)}
        />
      )}
    </Modal>
  );
}
