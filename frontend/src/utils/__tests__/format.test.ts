import { describe, it, expect, vi, afterEach } from "vitest";
import {
  changeBaseLabel,
  fmtMonthDay,
  clampPct,
  daysUntilYmd,
  parseYmd,
  convertUsdToKrw,
  depositTotalKrw,
  fmtKrwOrDash,
  formatUsdAsKrw,
  fmtKrw,
  fmtKrwPrice,
  fmtKrwPreview,
  fmtKrwShort,
  fmtMonth,
  fmtNativePrice,
  fmtPct,
  fmtPctPlain,
  fmtUsd,
  fmtUsdPrice,
  fmtFxRate,
  fmtDateTime,
  localMonth,
  localToday,
  relativeTime,
} from "@/utils/format";

describe("fmtUsd / fmtUsdPrice / fmtNativePrice", () => {
  it("fmtUsd는 소수 자릿수를 상한으로 쓴다", () => {
    expect(fmtUsd(1234.5)).toBe("$1,234.5");
    expect(fmtUsd(1234.5, 0)).toBe("$1,235");
  });
  it("fmtUsdPrice는 센트까지 고정", () => {
    expect(fmtUsdPrice(512.3)).toBe("$512.30");
  });
  it("달러 금액에 천 단위 콤마, 음수는 부호를 기호 앞에 (plans/184 C1)", () => {
    expect(fmtUsdPrice(12345)).toBe("$12,345.00");
    expect(fmtUsdPrice(-3.5)).toBe("-$3.50");
    expect(fmtUsd(-50)).toBe("-$50");
  });
  it("국내 주문가는 만원 축약 없이 원 단위 (plans/101 A2)", () => {
    expect(fmtNativePrice(54300, "KOSPI")).toBe("54,300원");
    expect(fmtNativePrice(512.3, "NASDAQ")).toBe("$512.30");
  });
});

describe("fmtKrwPrice", () => {
  it("정수 주가를 원 단위로 표시한다", () => {
    expect(fmtKrwPrice(20_000)).toBe("20,000원");
    expect(fmtKrwPrice(150_000)).toBe("150,000원");
  });

  it("소수점 이하는 버린다", () => {
    expect(fmtKrwPrice(20_000.9)).toBe("20,000원");
    expect(fmtKrwPrice(1_234.56)).toBe("1,234원");
  });

  it("0을 처리한다", () => {
    expect(fmtKrwPrice(0)).toBe("0원");
  });
});

describe("fmtKrw", () => {
  it("억원 단위 변환", () => {
    expect(fmtKrw(150_000_000)).toBe("1.50억원");
    expect(fmtKrw(100_000_000)).toBe("1.00억원");
  });

  it("만원 단위 변환", () => {
    expect(fmtKrw(50_000)).toBe("5만원");
    expect(fmtKrw(10_000)).toBe("1만원");
  });

  it("원 단위 변환", () => {
    expect(fmtKrw(3_000)).toBe("3,000원");
    expect(fmtKrw(0)).toBe("0원");
  });

  it("소수점 절삭 (원 단위)", () => {
    expect(fmtKrw(3500.75)).toBe("3,500원");
    expect(fmtKrw(9999.99)).toBe("9,999원");
  });

  it("음수 처리", () => {
    expect(fmtKrw(-150_000_000)).toBe("-1.50억원");
    expect(fmtKrw(-50_000)).toBe("-5만원");
  });
});

describe("fmtKrwShort", () => {
  it("억 단위 (원 없음)", () => {
    expect(fmtKrwShort(150_000_000)).toBe("1.5억");
  });

  it("만 단위 (원 없음)", () => {
    expect(fmtKrwShort(50_000)).toBe("5만");
  });

  it("소수점 절삭 (원 단위)", () => {
    expect(fmtKrwShort(3500.75)).toBe("3,500");
  });
});

describe("fmtKrwPreview", () => {
  it("만원 미만은 콤마 구분 원 단위만 표시", () => {
    expect(fmtKrwPreview(3_000)).toBe("3,000원");
    expect(fmtKrwPreview(0)).toBe("0원");
  });

  it("만원 이상은 콤마 구분 + 억/만원 단위 병기", () => {
    expect(fmtKrwPreview(5_000_000)).toBe("5,000,000원 (500만원)");
    expect(fmtKrwPreview(150_000_000)).toBe("150,000,000원 (1.50억원)");
  });

  it("음수 처리", () => {
    expect(fmtKrwPreview(-50_000)).toBe("-50,000원 (-5만원)");
  });
});

describe("fmtMonth", () => {
  it("YYYY-MM → YYYY년 M월 변환", () => {
    expect(fmtMonth("2025-05")).toBe("2025년 5월");
    expect(fmtMonth("2024-01")).toBe("2024년 1월");
    expect(fmtMonth("2024-12")).toBe("2024년 12월");
  });
});

describe("fmtPct", () => {
  it("양수에는 + 접두사", () => {
    expect(fmtPct(5.23)).toBe("+5.23%");
    expect(fmtPct(0)).toBe("+0.00%");
  });

  it("음수는 그대로", () => {
    expect(fmtPct(-3.1)).toBe("-3.10%");
  });

  it("null이면 대시 반환", () => {
    expect(fmtPct(null)).toBe("—");
  });

  it("digits 파라미터 적용", () => {
    expect(fmtPct(5.2345, 1)).toBe("+5.2%");
  });
});

describe("clampPct", () => {
  it("범위 안이면 그대로 반환", () => {
    expect(clampPct(42)).toBe(42);
  });

  it("100을 넘으면 100으로 클램프", () => {
    expect(clampPct(150)).toBe(100);
  });

  it("음수면 0으로 클램프", () => {
    expect(clampPct(-10)).toBe(0);
  });
});

describe("convertUsdToKrw", () => {
  it("정상 변환", () => {
    expect(convertUsdToKrw(100, 1350)).toBe(135000);
  });
  it("반올림 적용", () => {
    expect(convertUsdToKrw(1.5, 1333)).toBe(2000);
  });
  it("usd가 null이면 0 반환", () => {
    expect(convertUsdToKrw(null, 1350)).toBe(0);
  });
  it("rate가 null이면 0 반환", () => {
    expect(convertUsdToKrw(100, null)).toBe(0);
  });
});

describe("formatUsdAsKrw", () => {
  it("정상 포맷", () => {
    expect(formatUsdAsKrw(100, 1350)).toBe("≈ ₩135,000");
  });
  it("변환 결과가 0이면 null 반환", () => {
    expect(formatUsdAsKrw(null, 1350)).toBeNull();
    expect(formatUsdAsKrw(100, null)).toBeNull();
  });
});

describe("relativeTime", () => {
  afterEach(() => vi.useRealTimers());

  const nowIso = (offsetMs: number) => new Date(Date.now() - offsetMs).toISOString();

  it("방금 전 — 1분 미만", () => {
    expect(relativeTime(nowIso(30_000))).toBe("방금 전");
  });

  it("N분 전 — 1시간 미만", () => {
    expect(relativeTime(nowIso(5 * 60_000))).toBe("5분 전");
  });

  it("N시간 전 — 1일 미만", () => {
    expect(relativeTime(nowIso(3 * 3_600_000))).toBe("3시간 전");
  });

  it("N일 전 — 30일 미만", () => {
    expect(relativeTime(nowIso(2 * 86_400_000))).toBe("2일 전");
  });

  it("N개월 전 — 30일 이상", () => {
    expect(relativeTime(nowIso(60 * 86_400_000))).toBe("2개월 전");
  });
});

describe("fmtMonthDay", () => {
  it("앞자리 0 없이 월/일", () => {
    expect(fmtMonthDay("2026-03-05")).toBe("3/5");
    expect(fmtMonthDay("2026-12-31")).toBe("12/31");
  });
});

describe("parseYmd / daysUntilYmd", () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  it("YYYY-MM-DD를 숫자로 분해한다", () => {
    expect(parseYmd("2026-01-09")).toEqual({ year: 2026, month: 1, day: 9 });
  });

  it("로컬 자정 기준 남은 일수 — 오늘 0, 지나면 음수", () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date(2026, 11, 20, 23, 30));
    expect(daysUntilYmd("2026-12-20")).toBe(0);
    expect(daysUntilYmd("2026-12-31")).toBe(11);
    expect(daysUntilYmd("2026-12-19")).toBe(-1);
  });
});

describe("localToday", () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  it("로컬 날짜 기준 YYYY-MM-DD (UTC 날짜가 아니다)", () => {
    vi.useFakeTimers();
    // 로컬 자정 직후 — UTC 기준(KST)이면 전날이 되는 시각
    vi.setSystemTime(new Date(2026, 9, 10, 0, 30));
    expect(localToday()).toBe("2026-10-10");
  });

  it("월·일 두 자리 패딩", () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date(2026, 0, 5, 12, 0));
    expect(localToday()).toBe("2026-01-05");
  });
});

describe("localMonth", () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  it("매월 1일 로컬 자정 직후에도 이번 달 (UTC 기준이면 전월)", () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date(2026, 10, 1, 0, 30));
    expect(localMonth()).toBe("2026-11");
  });

  it("1월 두 자리 패딩", () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date(2026, 0, 1, 8, 59));
    expect(localMonth()).toBe("2026-01");
  });
});

describe("fmtDateTime", () => {
  it('ko-KR 로컬 날짜·시각 표기 (인라인 toLocaleString("ko-KR")과 동일)', () => {
    const iso = "2026-10-14T08:30:00Z";
    expect(fmtDateTime(iso)).toBe(new Date(iso).toLocaleString("ko-KR"));
    expect(fmtDateTime(iso)).toMatch(/^2026\. 10\. 14\./);
  });
});

describe("원 단위 음수 절사 (plans/113 D2)", () => {
  it("음수는 0 방향으로 자른다 — 1원 크게 보이지 않는다", () => {
    expect(fmtKrw(-1234.5)).toBe("-1,234원");
    expect(fmtKrw(-0.3)).toBe("0원");
    expect(fmtKrwPrice(-1234.9)).toBe("-1,234원");
    expect(fmtKrwShort(-999.9)).toBe("-999");
    expect(fmtKrw(1234.9)).toBe("1,234원");
  });
});

describe("plans/116 C6·C3·C4 포맷", () => {
  it("억 경계 반올림은 억 단위로 표시", () => {
    expect(fmtKrw(99_995_000)).toBe("1.00억원");
    expect(fmtKrw(99_994_999)).toBe("9,999만원");
    expect(fmtKrwShort(99_995_000)).toBe("1.0억");
  });

  it("음수도 억 경계·만 단위 반올림이 양수와 대칭(plans/117 C7)", () => {
    expect(fmtKrw(-99_995_000)).toBe("-1.00억원");
    expect(fmtKrw(-99_994_999)).toBe("-9,999만원");
    expect(fmtKrw(-15_000)).toBe("-2만원");
    expect(fmtKrwShort(-99_995_000)).toBe("-1.0억");
  });

  it("depositTotalKrw — 달러가 있는데 환율이 없으면 null", () => {
    expect(depositTotalKrw({ deposit_krw: 1000, deposit_usd: 3000 }, null)).toBeNull();
    expect(depositTotalKrw({ deposit_krw: 1000, deposit_usd: 2 }, 1400)).toBe(3800);
    expect(depositTotalKrw({ deposit_krw: 1000, deposit_usd: null }, null)).toBe(1000);
  });

  it("fmtKrwOrDash", () => {
    expect(fmtKrwOrDash(null)).toBe("—");
    expect(fmtKrwOrDash(3000)).toBe("3,000원");
  });
});

describe("fmtFxRate (plans/134)", () => {
  it("환율은 소수 1자리까지 — 홈과 환전 계획이 같은 자릿수", () => {
    expect(fmtFxRate(1385.64)).toBe("1,385.6원");
    expect(fmtFxRate(1350)).toBe("1,350원");
  });
});

describe("changeBaseLabel", () => {
  // 2026-12-07 09:00 KST(00:00 UTC)
  const now = new Date("2026-12-07T00:00:00Z");
  it("기준일이 KST 어제면 '어제보다'", () => {
    expect(changeBaseLabel("2026-12-06", now)).toBe("어제보다");
  });
  it("주말 뒤 월요일엔 금요일 날짜로", () => {
    expect(changeBaseLabel("2026-12-04", now)).toBe("12/4 대비");
  });
  it("UTC로는 아직 전날인 KST 새벽에도 KST 기준으로 판단한다", () => {
    // 2026-12-07 01:00 KST = 12-06 16:00 UTC
    expect(changeBaseLabel("2026-12-06", new Date("2026-12-06T16:00:00Z"))).toBe("어제보다");
  });
});

describe("fmtPctPlain", () => {
  it("부호 없이 쓰고 값이 없으면 —", () => {
    expect(fmtPctPlain(6.4)).toBe("6.40%");
    expect(fmtPctPlain(null)).toBe("—");
  });
});
