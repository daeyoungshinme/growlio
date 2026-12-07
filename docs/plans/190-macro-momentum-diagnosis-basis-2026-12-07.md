# 계획190 — 매크로 위험지수 속도 가산 · 진단 카드 기준 시각

## Context

remaining-tasks P4 두 항목을 사용자 결정(2026-12-07)대로 처리한다.

- **매크로 점수**: 지금은 지표의 **수준**만 본다. 그래서 금리커브 역전 해소, 하이일드 스프레드 급확대, VIX 급등처럼 **변화 속도**로 오는 위험 신호를 늦게 잡는다(137 이관)
- **진단 카드(b)**: 상태 배지는 화면의 로컬 분석(`analyzed_at`, 실시간 예수금 가능)으로 정하고, 시점 판정은 서버 drift-summary(동기화 스냅샷)로 정한다. 두 값이 어긋날 수 있다(138 이관). 사용자 결정은 (b) **각 배지 옆에 기준 시각 표기**다. 판정 로직은 바꾸지 않는다

## A. 매크로 점수 — 속도 가산

가산 규칙(`market_signal_scoring.py`, 순수 함수):

| 지표 | 규칙 | 가산 | 지표 상한 |
|---|---|---|---|
| VIX | 5거래일 전 대비 +30% 이상이고 현재 ≥20 | +2 | 4 |
| 하이일드 스프레드 | 약 1개월 전 대비 +1.0%p 이상 | +2 | 4 |
|  | +0.5%p 이상 | +1 |  |
| 금리커브(10Y−2Y) | 현재 >0이고 최근 126관측(약 6개월) 안 최저 <0(역전 해소) | +2 | 3 |

- 각 지표 응답에 `momentum_points`·`momentum_reason`을 더했다. 배너 상세 문구 앞에 "사유(+N점)"를 붙인다(`marketSignalRows.withMomentum`)
- 금리커브는 관측이 63개보다 적으면 가산하지 않는다(짧은 창은 잘못 판정한다)
- 복합 점수의 최대값·구간(GREEN ≤6, YELLOW ≤15)은 그대로다. 가산은 지표 상한 안에서만 쌓인다

### 백테스트 근거 (FRED 일별 값, 다음 60일 S&P500 최대 낙폭)

| 규칙 | 켜진 날 비율 | 켜진 날 평균 낙폭 | 꺼진 날 |
|---|---|---|---|
| VIX +30% | 2.7% | −6.1% | −4.5% |
| HY +1.0%p | — | −6.6% | — (FRED가 3년치만 제공) |
| 커브 해소, 126관측 창 | 10.7% | −10.3% | −3.8% |

- 커브 규칙 창 비교: 252관측 창은 19%의 날에 켜져 너무 잦았고, 63관측 창은 신호가 없었다. 그래서 126관측을 택했다
- 사례: 세 지표 합이 5점 이상이 된 첫날이 COVID는 02-27 → 02-24로, 2025-04 관세는 04-03 → 03-28로 앞당겨졌다
- 최근 3개월: 69일 중 16일에 가산이 있었고, 현재는 0점

### 영향

- 복합 점수를 쓰는 **AUTO 실행 게이트**(hysteresis 2회 확정)와 **전술 `use_macro` 국면**이 급변 구간에서 더 일찍 방어로 간다
- 전술 백테스트의 매크로 근사(VIX 수준만)는 바꾸지 않았다. 과거 재현용이라 실시간 점수와 일부러 분리해 두었다

## B. 진단 카드 기준 시각 (b)

- 백엔드 `PortfolioDriftSummary.basis_synced_at`: 포트폴리오 범위 계좌(범위가 없으면 활성 계좌 전체)의 `last_synced_at` 중 가장 최근 값. 조회가 실패하면 None
- 프론트 `RebalancingDiagnosisCard`:
  - 상태 배지 밑에 "이탈 상태: 화면 분석 · N분 전"을 보인다(`analyzed_at`이 있을 때만)
  - 시점 블록에 "시점 판정: 서버 · 마지막 동기화 N시간 전 기준"을 보인다. 기록이 없으면 "동기화 기록 기준"

## 변경 파일

- 백엔드: `services/market_signal/{market_signal_scoring,market_signal_indicators}.py`, `schemas/rebalancing/drift.py`, `services/rebalancing/drift_summary_service.py`
- 프론트: `api/{marketSignals,rebalancing}.ts`, `utils/marketSignalRows.ts`, `components/rebalancing/RebalancingDiagnosisCard.tsx`
- 테스트: `tests/test_market_signal_momentum.py`(신규 19), `tests/test_drift_summary_service.py`, `utils/__tests__/marketSignalRows.test.ts`, `__tests__/components.rebalancingDiagnosisCard.test.tsx`

마이그레이션 없음. 응답 필드는 추가만 했으므로 persist 캐시 버스터는 필요 없다.

## 검증

- 백엔드 ruff·format·mypy 통과, pytest 4770 통과, 커버리지 94.31%
- 프론트 lint(`--max-warnings 0`)·format·typecheck 통과, vitest 2470 통과
