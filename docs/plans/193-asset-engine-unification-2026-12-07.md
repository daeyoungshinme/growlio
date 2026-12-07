# 계획193 — 총자산 계산 엔진 통합 (105 이관)

## Context

총자산을 계산하는 곳이 두 군데였다.

| 엔진 | 쓰는 곳 |
|---|---|
| `composition_calculator.build_asset_totals` | 홈 총자산·자산 배분·목표 달성률·주식 수익률, 적립, 챌린지, 투자 계획 |
| `portfolio_service._calc_account_amounts`(overview·`compute_total_assets_krw`) | 자산탭, 리밸런싱 분석, 목표 추천, 배당 계획, 인사이트, 홈 "주식 평가손익" |

계좌 금액을 각자 계산해 다음 경우에 결과가 갈렸다.
- **스냅샷 없는 증권 계좌**: 홈은 보유종목+예수금, 자산탭·추천은 `manual_amount`가 없으면 0원
- **매입원가가 0으로 저장된 스냅샷**: 홈은 보유종목으로 재계산, 자산탭은 0
- **스냅샷 없는 증권 계좌에 보유종목과 수기 금액이 함께 있을 때**: 홈은 보유종목, 자산탭은 수기 금액

운영 읽기 전용 점검(2026-12-07): 사용자 4명 모두 두 엔진의 결과가 같았다. 스냅샷 없는 활성 계좌와 매입원가 0 스냅샷은 0건 — 갈림은 잠재 결함이다.

## 변경

- `services/portfolio/account_valuation.py` 신설: `value_account(acc, snap, positions, usd_rate) -> AccountValuation(amount, invested, pnl, stock_equity, cash, positions)`. 두 엔진과 `compute_total_assets_krw`가 이것만 쓴다. 합계·버킷 누적은 각 엔진에 남긴다
- 규칙:
  - 스냅샷 있음: 금액은 스냅샷. 매입원가·손익은 저장값을 쓰되, 0원 저장인데 보유종목이 있으면 보유종목으로 재계산. 주식 평가액은 보유종목 현재가, 보유종목 행이 없으면 전액 예수금
  - 스냅샷 없는 증권 계좌: 보유종목+예수금(달러는 환율 환산), 둘 다 없으면 수기 금액을 주식으로(홈 기존 규칙)
  - 그 외: 수기 금액(부동산은 대출 차감)
- 홈 주식 수익률의 매입원가는 **보유종목 행이 있는 계좌만** 더한다(평가액이 보유종목 기준이라서. 기존 홈 동작 유지)
- 환율은 스냅샷 없는 증권 계좌에 달러 예수금이 있을 때만 조회한다(`usd_rate_if_needed` — overview·목표 추천)

## 확인

- 운영 DB 읽기 전용, 사용자 전원: 통합 전(main)과 후의 두 엔진 출력(JSON, overview 전체 필드)이 **바이트 단위로 같다**. 통합 후에도 두 엔진끼리 차이 0건
- 백엔드 ruff·format·mypy 통과, pytest 전체 통과(아래 검증)

## 하지 않은 것

- **OTHER 시장의 세무 기준**(105 같은 항목): 세법 판단이 필요해 보류를 유지한다(remaining-tasks P4로 분리)
- 홈 "주식 수익률"(보유종목 현재가 재평가)과 "주식 평가손익"(스냅샷 저장 손익)은 정의가 다른 두 지표라 합치지 않았다. 같은 계좌 금액 함수에서 나온다

## 변경 파일

- `services/portfolio/{account_valuation(신규),composition_calculator,portfolio_service}.py`, `services/goal/goal_horizon_recommendation_service.py`
- 테스트: `tests/test_account_valuation.py`(신규 — 옛 `_calc_account_amounts` 테스트 이관), `tests/test_portfolio_service_helpers.py`, `tests/test_goal_recommendation*.py`(환율 patch)

마이그레이션 없음. 프론트 변경 없음.
