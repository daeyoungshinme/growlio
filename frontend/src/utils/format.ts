/** 공유 포맷팅 유틸리티 — 금액, 날짜, 퍼센트 표기 */

import { isOverseasMarket } from "@/constants/markets";

/**
 * 금액을 억원/만원/원 단위로 변환 (음수 지원)
 * 예: 150_000_000 → "1.50억원", 50_000 → "5만원", 3_000 → "3,000원"
 */
/** 만 단위 반올림 — 부호와 무관하게 절댓값으로 반올림한다. Math.round(-9999.5)는 -9999라
 * -99,995,000이 "-9,999만원"(양수는 "1.00억원")으로 어긋났다(plans/117 C7). */
function roundMan(n: number): number {
  return Math.sign(n) * Math.round(Math.abs(n) / 1e4);
}

export function fmtKrw(n: number): string {
  // 억 경계는 만 단위로 반올림한 값으로 판정 — 99,995,000이 "10,000만원"으로 보이지 않게(plans/116 C6)
  if (Math.abs(roundMan(n)) >= 1e4) return `${(n / 1e8).toFixed(2)}억원`;
  if (Math.abs(n) >= 1e4) return `${roundMan(n).toLocaleString("ko-KR")}만원`;
  // 원 단위 절사는 0 방향 — floor면 음수가 커져 -0.3이 "-1원"이 된다
  return `${(Math.trunc(n) || 0).toLocaleString("ko-KR")}원`;
}

/** 금액을 모를 때(환율 미로딩 등) "—" — 그 외엔 fmtKrw */
export function fmtKrwOrDash(n: number | null | undefined): string {
  return n == null ? "—" : fmtKrw(n);
}

/**
 * 주가 표시용 — 만원/억원 축약 없이 원 단위 그대로 표시
 * 예: 20_000 → "20,000원", 150_000 → "150,000원"
 */
export function fmtKrwPrice(n: number): string {
  return `${(Math.trunc(n) || 0).toLocaleString("ko-KR")}원`;
}

/**
 * 달러 금액 — 예: fmtUsd(1234.5) → "$1,234.5", fmtUsd(1234.5, 0) → "$1,235"
 */
export function fmtUsd(n: number, maxFractionDigits = 2): string {
  // 음수는 "-$50" — 부호를 기호 앞에 둔다("$-50"은 손익·차액에서 어색하다)
  const sign = n < 0 ? "-" : "";
  return `${sign}$${Math.abs(n).toLocaleString("en-US", { maximumFractionDigits: maxFractionDigits })}`;
}

/** 달러 금액 정수 — 환전 필요·보유 달러처럼 센트가 의미 없는 금액. 예: 1234.6 → "$1,235" */
export function fmtUsdWhole(n: number): string {
  return fmtUsd(n, 0);
}

/** USD/KRW 환율 — 홈·환전 계획이 같은 자릿수로 보이게 소수 1자리. 예: 1385.64 → "1,385.6원" */
export function fmtFxRate(n: number): string {
  return `${n.toLocaleString("ko-KR", { maximumFractionDigits: 1 })}원`;
}

/** 달러 주가·금액 — 센트까지 고정 2자리, 천 단위 콤마. 예: 512.3 → "$512.30", 12345 → "$12,345.00" */
export function fmtUsdPrice(n: number): string {
  const sign = n < 0 ? "-" : "";
  return `${sign}$${Math.abs(n).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

/** 주문가·체결가처럼 시장 통화 그대로인 주가 — 해외는 달러, 국내는 원 단위(만원 축약 없음) */
export function fmtNativePrice(price: number, market: string): string {
  return isOverseasMarket(market) ? fmtUsdPrice(price) : fmtKrwPrice(price);
}

/**
 * 차트 레이블용 간략 포맷 (단위 없이 짧게)
 * 예: 150_000_000 → "1.5억", 50_000 → "5만"
 */
export function fmtKrwShort(n: number): string {
  if (Math.abs(roundMan(n)) >= 1e4) return `${(n / 1e8).toFixed(1)}억`;
  if (Math.abs(n) >= 1e4) return `${roundMan(n).toLocaleString("ko-KR")}만`;
  return `${(Math.trunc(n) || 0).toLocaleString("ko-KR")}`;
}

/**
 * 입력 중인 금액을 콤마 구분 + 억/만원 단위 병기로 표시 (실시간 입력값 확인용)
 * 예: 5_000_000 → "5,000,000원 (500만원)", 3_000 → "3,000원"
 */
export function fmtKrwPreview(n: number): string {
  const exact = `${Math.floor(n).toLocaleString("ko-KR")}원`;
  if (Math.abs(n) < 1e4) return exact;
  return `${exact} (${fmtKrw(n)})`;
}

/**
 * USD → KRW 환산 (반올림). rate가 없으면 0 반환.
 * 예: convertUsdToKrw(100, 1350) → 135000
 */
export function convertUsdToKrw(
  usd: number | null | undefined,
  rate: number | null | undefined,
): number {
  if (!usd || !rate) return 0;
  return Math.round(usd * rate);
}

/**
 * 원화 + 달러 예수금 합계(원). 달러 예수금이 있는데 환율이 없으면 null — 1:1로 더하면 $3,000이 3,000원으로
 * 보인다(plans/116 C3). 호출부는 null일 때 원화만 보여주고 "환율 조회 중"을 붙인다.
 */
export function depositTotalKrw(
  account: { deposit_krw?: number | null; deposit_usd?: number | null },
  rate: number | null | undefined,
): number | null {
  const krw = account.deposit_krw ?? 0;
  const usd = account.deposit_usd ?? 0;
  if (usd <= 0) return krw;
  return rate ? krw + convertUsdToKrw(usd, rate) : null;
}

/**
 * USD → KRW 환산 후 포맷. rate가 없으면 null 반환.
 * 예: formatUsdAsKrw(100, 1350) → "≈ ₩135,000"
 */
export function formatUsdAsKrw(
  usd: number | null | undefined,
  rate: number | null | undefined,
): string | null {
  const krw = convertUsdToKrw(usd, rate);
  if (!krw) return null;
  return `≈ ₩${krw.toLocaleString("ko-KR")}`;
}

/**
 * "YYYY-MM" 형식을 "YYYY년 M월"로 변환
 * 예: "2025-05" → "2025년 5월"
 */
export function fmtMonth(monthStr: string): string {
  const [year, month] = monthStr.split("-").map(Number);
  return `${year}년 ${month}월`;
}

/**
 * 백엔드 날짜 문자열 "YYYY-MM-DD"를 숫자로 분해한다. `new Date("YYYY-MM-DD")`는 UTC 자정으로 해석돼
 * KST 외 타임존에서 하루 밀릴 수 있으므로, 로컬 날짜가 필요하면 이 값으로 `new Date(y, m - 1, d)`를 만든다.
 */
export function parseYmd(dateStr: string): { year: number; month: number; day: number } {
  const [year = NaN, month = NaN, day = NaN] = dateStr.split("-").map(Number);
  return { year, month, day };
}

/** "YYYY-MM-DD" → "M/D" (앞자리 0 없음). 짧은 날짜 배지용. */
export function fmtMonthDay(ymd: string): string {
  const { month, day } = parseYmd(ymd);
  return `${month}/${day}`;
}

/** ISO 시각 → 로컬 날짜·시각 표기 (예: "2026. 10. 14. 오후 5:30:00") */
export function fmtDateTime(iso: string): string {
  return new Date(iso).toLocaleString("ko-KR");
}

/** 사용자 로컬(KST) 기준 오늘 "YYYY-MM-DD" — `toISOString()`은 UTC라 KST 오전 9시 전엔 전날이 된다 */
export function localToday(): string {
  const d = new Date();
  const mm = String(d.getMonth() + 1).padStart(2, "0");
  const dd = String(d.getDate()).padStart(2, "0");
  return `${d.getFullYear()}-${mm}-${dd}`;
}

/** 사용자 로컬(KST) 기준 이번 달 "YYYY-MM" — `toISOString()`은 UTC라 매월 1일 오전 9시 전엔 전월이 된다 */
export function localMonth(): string {
  return localToday().slice(0, 7);
}

/** "YYYY-MM-DD"까지 로컬 자정 기준 남은 일수 (지났으면 음수) */
export function daysUntilYmd(dateStr: string): number {
  const { year, month, day } = parseYmd(dateStr);
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  return Math.round((new Date(year, month - 1, day).getTime() - today.getTime()) / 86_400_000);
}

/**
 * 퍼센트 포맷 (양수는 "+" 접두사 포함)
 * 예: 5.23 → "+5.23%", -3.1 → "-3.10%"
 */
export function fmtPct(n: number | null, digits = 2): string {
  if (n == null) return "—";
  return `${n >= 0 ? "+" : ""}${n.toFixed(digits)}%`;
}

/** 부호 없는 퍼센트 — 배당수익률처럼 증감이 아닌 비율. 예: 6.4 → "6.40%" */
export function fmtPctPlain(n: number | null, digits = 2): string {
  return n == null ? "—" : `${n.toFixed(digits)}%`;
}

/**
 * 홈 "전일 대비"의 기준 문구 — 기준일(YYYY-MM-DD, KST)이 어제면 "어제보다", 아니면 "M/D 대비"(주말·휴일 뒤)
 */
export function changeBaseLabel(baseDate: string, now: Date = new Date()): string {
  const kstYesterday = new Date(now.getTime() + 9 * 3600_000 - 86_400_000)
    .toISOString()
    .slice(0, 10);
  if (baseDate === kstYesterday) return "어제보다";
  const [, m, d] = baseDate.split("-");
  return `${Number(m)}/${Number(d)} 대비`;
}

/**
 * 0 이상이면 "+"를 붙여 포맷 (금액 등 fmtPct가 아닌 값)
 * 예: fmtSigned(10000, fmtKrw) → "+1만원"
 */
export function fmtSigned(n: number, format: (v: number) => string): string {
  return `${n >= 0 ? "+" : ""}${format(n)}`;
}

/**
 * 진행률(%) 값을 프로그레스 바 렌더링용으로 0~100 범위에 클램프
 * 예: clampPct(120) → 100, clampPct(-5) → 0
 */
export function clampPct(pct: number): number {
  return Math.min(Math.max(pct, 0), 100);
}

/**
 * 합계 대비 비중(%) — 합계가 0 이하면 0 (0 나누기 방지)
 * 예: pctOf(25, 200) → 12.5, pctOf(10, 0) → 0
 */
export function pctOf(part: number, total: number): number {
  return total > 0 ? (part / total) * 100 : 0;
}

/**
 * ISO 날짜 문자열(또는 epoch ms)을 현재 시각 기준 상대 시간으로 변환
 * 예: "3일 전", "오늘", "1시간 전"
 */
export function relativeTime(at: string | number): string {
  const diffMs = Date.now() - new Date(at).getTime();
  const diffMin = Math.floor(diffMs / 60_000);
  const diffHr = Math.floor(diffMs / 3_600_000);
  const diffDay = Math.floor(diffMs / 86_400_000);
  if (diffDay >= 30) {
    const diffMonth = Math.floor(diffDay / 30);
    return `${diffMonth}개월 전`;
  }
  if (diffDay >= 1) return `${diffDay}일 전`;
  if (diffHr >= 1) return `${diffHr}시간 전`;
  if (diffMin >= 1) return `${diffMin}분 전`;
  return "방금 전";
}

/** 분 → "45분" / "2시간" / "3시간 10분" */
export function fmtDurationMinutes(minutes: number): string {
  const hours = Math.floor(minutes / 60);
  const mins = minutes % 60;
  if (hours === 0) return `${mins}분`;
  return mins === 0 ? `${hours}시간` : `${hours}시간 ${mins}분`;
}
