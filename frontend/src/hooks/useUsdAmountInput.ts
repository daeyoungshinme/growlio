import { useState } from "react";
import { useExchangeRate } from "@/hooks/useExchangeRate";
import { convertUsdToKrw } from "@/utils/format";

type AmountCurrency = "KRW" | "USD";

export const USD_CONVERSION_ERROR =
  "환율 정보를 불러오지 못해 달러 금액을 원화로 환산할 수 없습니다";

/**
 * 거래 금액의 달러 입력 상태 — 저장되는 값은 항상 원화(`setAmountKrw`)이고 달러는 입력 보조다.
 * 환율 없이 USD로 바꾸면 원화 금액을 비운다: 남겨 두면 빈 `$` 칸 뒤로 이전 원화 금액이 저장됐다(plans/95 F3·98 B).
 */
export function useUsdAmountInput(
  amountKrw: number,
  setAmountKrw: (krw: number) => void,
  /** 수정할 거래의 저장된 달러 금액 — 있으면 달러 입력으로 연다(원화는 저장값 그대로, plans/265) */
  initialUsd?: number | null,
) {
  const usdRate = useExchangeRate();
  const [currency, setCurrency] = useState<AmountCurrency>(initialUsd ? "USD" : "KRW");
  const [amountUsd, setAmountUsd] = useState(initialUsd ?? 0);

  const switchCurrency = (c: AmountCurrency) => {
    if (c === currency) return;
    setCurrency(c);
    if (c === "KRW") {
      setAmountUsd(0);
      return;
    }
    const usd = usdRate && amountKrw ? parseFloat((amountKrw / usdRate).toFixed(2)) : 0;
    setAmountUsd(usd);
    setAmountKrw(convertUsdToKrw(usd, usdRate));
  };

  const changeUsd = (usd: number) => {
    setAmountUsd(usd);
    setAmountKrw(convertUsdToKrw(usd, usdRate));
  };

  const reset = () => {
    setCurrency("KRW");
    setAmountUsd(0);
  };

  /** 저장된 달러 거래를 수정하러 열 때 — 원화 금액을 지금 환율로 다시 계산하지 않는다 */
  const startUsd = (usd: number) => {
    setCurrency("USD");
    setAmountUsd(usd);
  };

  /**
   * 저장할 `amount_usd` — 달러로 입력한 배당만 값. 수정 중 원화로 바꾼 배당은 null(달러 표시 지움),
   * 그 밖은 보내지 않는다(서버가 원화 금액이 바뀐 경우만 옛 달러 금액을 지운다).
   */
  const amountUsdField = (txType: string, editing: boolean): number | null | undefined => {
    if (txType !== "DIVIDEND") return undefined;
    if (currency === "USD" && amountUsd > 0) return amountUsd;
    return editing ? null : undefined;
  };

  /** 제출 전 가드 — USD 배당인데 환율이 없으면 원화 환산이 불가능하다. */
  const conversionError = (txType: string): string | null =>
    currency === "USD" && txType === "DIVIDEND" && !usdRate ? USD_CONVERSION_ERROR : null;

  return {
    currency,
    amountUsd,
    usdRate,
    switchCurrency,
    changeUsd,
    reset,
    startUsd,
    amountUsdField,
    conversionError,
  };
}
