import { useId, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Pencil, Trash2 } from "lucide-react";
import Modal, { ModalBody, ModalFooter } from "@/components/common/Modal";
import ConfirmModal from "@/components/common/ConfirmModal";
import type { AssetAccount } from "@/api/assets";
import {
  confirmEstimates,
  createTrade,
  deleteTrade,
  fetchAllTrades,
  updateTrade,
  type PeriodTrade,
  type TradeRecord,
  type TradeSide,
  type TradeUpdate,
} from "@/api/trades";
import { tradeSchema } from "@/schemas/trade";
import { useStockSearch } from "@/hooks/useStockSearch";
import { useExchangeRate } from "@/hooks/useExchangeRate";
import { useTradeDateUsdRate } from "@/hooks/useTradeDateUsdRate";
import { isOverseasMarket } from "@/constants/markets";
import { QUERY_KEYS } from "@/constants/queryKeys";
import { FORM_LABEL, INPUT_SM } from "@/constants/inputStyles";
import {
  TOUCH_TARGET_COMPACT_MOBILE_ONLY,
  TOUCH_TARGET_MIN,
  TOUCH_TARGET_ROW,
} from "@/constants/uiSizes";
import { invalidateTradeData } from "@/utils/queryInvalidation";
import { convertUsdToKrw, fmtFxRate, fmtKrwPrice, localToday } from "@/utils/format";
import { extractErrorMessage } from "@/utils/error";
import { toConfirmItem } from "@/utils/periodTrades";
import { toast } from "@/utils/toast";
import SegmentedControl from "@/components/common/SegmentedControl";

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

const SIDE_OPTIONS: { value: TradeSide; label: string }[] = [
  { value: "BUY", label: "매수" },
  { value: "SELL", label: "매도" },
];

/** 목록의 기록 거래 → 수정 대상 */
function toRecord(t: PeriodTrade | null | undefined): TradeRecord | null {
  if (!t?.trade_id) return null;
  return {
    id: t.trade_id,
    account_id: t.account_id,
    side: t.side,
    ticker: t.ticker,
    market: t.market,
    name: t.name,
    qty: t.qty,
    price_krw: t.price_krw,
    fee: t.fee,
    trade_date: t.trade_date,
    notes: t.notes,
    created_at: "",
  };
}

/** 창을 열 때 채울 단가 — 추정은 달러 단가가 있으면 달러, 단가를 모르는 추정은 직접 적게 비운다 */
function initialPrice(t: PeriodTrade | null | undefined): string {
  if (!t || t.price_estimated) return "";
  return String(t.price_usd ?? t.price_krw);
}

export default function TradeFormModal({
  accounts,
  prefill: prefillProp,
  defaultSide = "BUY",
  trade,
  onClose,
}: Props) {
  const prefill: TradePrefill | null | undefined = trade ?? prefillProp;
  const estimate = trade && !trade.trade_id ? trade : null;
  const initialRecord = toRecord(trade);
  const formId = useId();
  const qc = useQueryClient();
  const rate = useExchangeRate();
  const [accountId, setAccountId] = useState(prefill?.account_id ?? accounts[0]?.id ?? "");
  const [side, setSide] = useState<TradeSide>(trade?.side ?? defaultSide);
  const [stock, setStock] = useState<{ ticker: string; market: string; name: string } | null>(
    prefill ? { ticker: prefill.ticker, market: prefill.market, name: prefill.name } : null,
  );
  const [query, setQuery] = useState("");
  const [qty, setQty] = useState(trade ? String(trade.qty) : "");
  const [price, setPrice] = useState(initialPrice(trade));
  const [fee, setFee] = useState(trade?.fee != null ? String(trade.fee) : "");
  const [tradeDate, setTradeDate] = useState(trade?.trade_date ?? localToday());
  const [notes, setNotes] = useState(trade?.notes ?? "");
  const [error, setError] = useState<string | null>(null);
  // 기존 기록 수정 중이면 그 기록 — 수정 시 단가는 저장된 원화 그대로 다룬다(해외도 USD 역환산 없음)
  const [editing, setEditing] = useState<TradeRecord | null>(initialRecord);
  // 휴지통이 수정 아이콘 바로 옆이라 오탭이 잦다 — 매매 기록은 확인 후 삭제
  const [pendingDelete, setPendingDelete] = useState<TradeRecord | null>(null);
  const { suggestions, isSearching, search, clearSuggestions } = useStockSearch();

  const overseas = stock ? isOverseasMarket(stock.market) : false;
  // 추정은 채운 단가의 통화를 따른다 — 토스 해외 종목은 시장이 "US"라 시장만 보면 원화로 판정된다
  const priceInUsd = estimate
    ? estimate.price_usd != null || (estimate.price_estimated && overseas)
    : overseas && !editing;
  // 해외 단가는 거래일 환율(지난 날짜면 그날 종가)로 원화 환산한다 (plans/156)
  const tradeFx = useTradeDateUsdRate(tradeDate, priceInUsd, rate);

  const { data: records = [] } = useQuery<TradeRecord[]>({
    queryKey: QUERY_KEYS.tradesFor(accountId, stock?.ticker ?? "", stock?.market ?? ""),
    queryFn: () =>
      fetchAllTrades({ account_id: accountId, ticker: stock?.ticker, market: stock?.market }),
    enabled: !!accountId && !!stock && !trade,
  });

  const createMut = useMutation({
    mutationFn: createTrade,
    onSuccess: () => {
      void invalidateTradeData(qc);
      toast("매매 기록을 저장했습니다", "success");
      setQty("");
      setPrice("");
      setFee("");
      setNotes("");
    },
    onError: (e) => setError(extractErrorMessage(e, "저장에 실패했습니다")),
  });

  const resetFields = () => {
    setQty("");
    setPrice("");
    setFee("");
    setNotes("");
    setSide(defaultSide);
    setTradeDate(localToday());
  };

  const startEdit = (r: TradeRecord) => {
    setEditing(r);
    setError(null);
    setSide(r.side);
    setQty(String(r.qty));
    setPrice(String(r.price_krw));
    setFee(r.fee != null ? String(r.fee) : "");
    setTradeDate(r.trade_date);
    setNotes(r.notes ?? "");
  };

  const cancelEdit = () => {
    setEditing(null);
    resetFields();
  };

  const updateMut = useMutation({
    mutationFn: ({ id, data }: { id: string; data: TradeUpdate }) => updateTrade(id, data),
    onSuccess: () => {
      void invalidateTradeData(qc);
      toast("매매 기록을 수정했습니다", "success");
      // 목록에서 이 기록을 고치러 연 창이면 할 일이 끝났다
      if (initialRecord) onClose();
      else cancelEdit();
    },
    onError: (e) => setError(extractErrorMessage(e, "수정에 실패했습니다")),
  });

  const confirmMut = useMutation({
    mutationFn: confirmEstimates,
    onSuccess: ({ created }) => {
      void invalidateTradeData(qc);
      if (created) toast("매매 기록으로 확정했습니다", "success");
      else toast("이미 확정했거나 바뀐 추정입니다. 목록을 다시 확인해주세요", "error");
      onClose();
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
    const rawPrice = Number(price);
    if (priceInUsd && tradeFx.loading) {
      setError("거래일 환율을 불러오는 중입니다. 잠시 후 다시 저장해주세요");
      return;
    }
    if (priceInUsd && !tradeFx.rate) {
      setError("환율 정보를 불러오지 못해 해외 종목 단가를 원화로 환산할 수 없습니다");
      return;
    }
    const priceKrw = priceInUsd ? convertUsdToKrw(rawPrice, tradeFx.rate) : rawPrice;
    const parsed = tradeSchema.safeParse({
      account_id: accountId,
      side,
      ticker: stock?.ticker ?? "",
      market: stock?.market ?? "",
      qty: qty === "" ? undefined : Number(qty),
      price_krw: price === "" ? undefined : priceKrw,
      fee: fee === "" ? undefined : Number(fee),
      trade_date: tradeDate,
      notes: notes || undefined,
    });
    if (!parsed.success) {
      setError(parsed.error.issues[0]?.message ?? "입력값을 확인해주세요");
      return;
    }
    if (estimate) {
      const { qty: q, price_krw, fee: f, trade_date, notes: n } = parsed.data;
      confirmMut.mutate([
        { ...toConfirmItem(estimate), qty: q, price_krw, fee: f, trade_date, notes: n },
      ]);
      return;
    }
    if (editing) {
      const { side: s2, qty: q, price_krw, fee: f, trade_date, notes: n } = parsed.data;
      updateMut.mutate({
        id: editing.id,
        // 비운 수수료·메모는 null로 보내야 기존 값이 지워진다(undefined면 JSON에서 빠져 유지됨)
        data: { side: s2, qty: q, price_krw, fee: f ?? null, trade_date, notes: n ?? null },
      });
      return;
    }
    createMut.mutate({ ...parsed.data, name: stock?.name ?? "" });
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
              onChange={(e) => {
                // 수정 중 계좌를 바꾸면 목록은 새 계좌인데 "기록 수정"은 옛 계좌의 기록을 고친다 —
                // 종목 변경과 같이 수정 모드를 끝낸다(plans/118 C4)
                if (editing) cancelEdit();
                setAccountId(e.target.value);
              }}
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
              onChange={setSide}
              ariaLabel="매매 구분"
              stretch
            />
          )}

          <div>
            <label htmlFor="trade-stock" className={FORM_LABEL}>
              종목
            </label>
            {stock ? (
              <div className="flex items-center justify-between gap-2 rounded-lg border border-gray-200 dark:border-gray-700 px-3 py-2">
                <span className="text-sm text-gray-900 dark:text-gray-50 truncate">
                  {stock.name || stock.ticker}{" "}
                  <span className="text-xs text-gray-400 dark:text-gray-500">
                    {stock.ticker} · {stock.market}
                  </span>
                </span>
                {!prefill && (
                  <button
                    type="button"
                    onClick={() => {
                      // 수정 중 종목을 바꾸면 옛 기록을 덮어쓰게 된다 — 수정 모드를 끝내고 새 기록으로 입력
                      cancelEdit();
                      setStock(null);
                    }}
                    className={`${TOUCH_TARGET_COMPACT_MOBILE_ONLY} text-xs text-blue-600 dark:text-blue-400`}
                  >
                    변경
                  </button>
                )}
              </div>
            ) : (
              <>
                <input
                  id="trade-stock"
                  value={query}
                  onChange={(e) => {
                    setQuery(e.target.value);
                    search(e.target.value);
                  }}
                  placeholder="종목명 또는 티커 검색"
                  autoComplete="off"
                  className={`${INPUT_SM} w-full`}
                />
                {isSearching && (
                  <p className="mt-1 text-xs text-gray-400 dark:text-gray-500">검색 중...</p>
                )}
                {suggestions.length > 0 && (
                  <ul className="mt-1 max-h-48 overflow-y-auto rounded-lg border border-gray-200 dark:border-gray-700 divide-y divide-gray-100 dark:divide-gray-700">
                    {suggestions.map((s) => (
                      <li key={`${s.ticker}-${s.market}`}>
                        <button
                          type="button"
                          onClick={() => {
                            setStock({ ticker: s.ticker, market: s.market, name: s.name });
                            setQuery("");
                            clearSuggestions();
                          }}
                          className={`${TOUCH_TARGET_ROW} w-full px-3 py-2 text-left text-sm hover:bg-gray-50 dark:hover:bg-gray-800`}
                        >
                          {s.name}{" "}
                          <span className="text-xs text-gray-400 dark:text-gray-500">
                            {s.ticker} · {s.market}
                          </span>
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </>
            )}
          </div>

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
                value={price}
                onChange={(e) => setPrice(e.target.value)}
                className={`${INPUT_SM} w-full`}
              />
              {priceInUsd && price !== "" && (
                <p className="mt-1 text-xs text-gray-400 dark:text-gray-500">
                  {tradeFx.rate
                    ? `≈ ${fmtKrwPrice(convertUsdToKrw(Number(price), tradeFx.rate))} (${tradeFx.basis} ${fmtFxRate(tradeFx.rate)})`
                    : tradeFx.basis}
                </p>
              )}
            </div>
            <div>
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
            <div>
              <label htmlFor="trade-fee" className={FORM_LABEL}>
                수수료 (원, 선택)
              </label>
              <input
                id="trade-fee"
                type="number"
                inputMode="numeric"
                min="0"
                value={fee}
                onChange={(e) => setFee(e.target.value)}
                className={`${INPUT_SM} w-full`}
              />
            </div>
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
                      {r.qty.toLocaleString("ko-KR")}주 × {fmtKrwPrice(r.price_krw)}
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
