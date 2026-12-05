import { useState } from "react";
import { convertUsdToKrw } from "@/utils/format";
import { useExchangeRate } from "./useExchangeRate";

export function useCurrencyInput(initialKrw?: number, initialUsd?: number) {
  const [depositKrw, setDepositKrw] = useState<number | undefined>(initialKrw);
  const [depositUsd, setDepositUsd] = useState<number | undefined>(initialUsd);
  // 수정 모달은 바꾼 예수금만 보낸다 — 연 시점 값을 다시 보내면 그 사이 동기화된 값을 되돌리고,
  // 서버가 "금액을 고친 시각"을 찍어 낙폭 추매 여윳돈의 반영 전 추매가 사라진다(plans/178 A2)
  const [initial] = useState({ krw: initialKrw, usd: initialUsd });
  const usdRate = useExchangeRate();

  const usdAsKrw = convertUsdToKrw(depositUsd, usdRate);
  const totalKrw = (depositKrw ?? 0) + usdAsKrw;
  const hasAnyDeposit = (depositKrw ?? 0) > 0 || (depositUsd ?? 0) > 0;
  const usdPending = (depositUsd ?? 0) > 0 && usdRate == null;
  const krwChanged = depositKrw !== initial.krw;
  const usdChanged = depositUsd !== initial.usd;

  return {
    depositKrw,
    depositUsd,
    usdRate,
    usdAsKrw,
    totalKrw,
    hasAnyDeposit,
    usdPending,
    krwChanged,
    usdChanged,
    setDepositKrw,
    setDepositUsd,
  };
}
