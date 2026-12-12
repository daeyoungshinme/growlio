# 목표 역산 추천 서비스

> 공통 규칙은 `backend/app/services/CLAUDE.md`. 여기엔 **한 줄 요약 + 코드만 봐선 모르는 함정**만 적는다.

**목표 역산 추천 (`goal/`)**
- `goal_recommendation_service.py` — 전체 자산 기준 진입점(필요수익률 역산 → MVO, 자동 반영 없음). 1h 캐시 + stale(1d) SWR(`refresh_recommendation_in_background` 공용). **캐시 키는 사용자별 세대 포함 — 무효화는 `invalidate_goal_recommendation_caches`(세대 교체)로만, 세대는 설정을 읽기 *전에* `get_goal_recommendation_generation`으로 잡는다**(계산 중 저장이 옛 결과로 덮이는 경합). sync는 `positions_changed=True`일 때만 무효화
- `_goal_recommendation_common.py` — 세 진입점 공용 헬퍼·계산 골격(`import ... as _grc`, patch 경로도 여기 하나). **단 외부 조회(`get_historical_returns`/`fetch_weekly_krw_returns`/`build_portfolio_overview`)는 테스트가 진입점 모듈 경로로 patch하므로 진입점에 남기고 인자로 넘긴다**(옮기면 patch 수백 곳 무효화). 추천 출력은 `tests/test_goal_recommendation_snapshots.py`가 고정 — 리팩터링 후 반드시 통과, 의도적 변경 시만 `UPDATE_GOAL_SNAPSHOTS=1`
- `goal_age_recommendation_service.py`(연령대) · `goal_horizon_recommendation_service.py`(투자기간 × 세제유형, 최대 15조합 — 조합 정책·IRP 안전자산 30% 하한은 `goal_horizon_policy.py`)
- `_goal_dividend_suggestions.py` — 배당 목표 후보 제안·가중평균(`_gds`). 배당수익률 조회는 `_grc._fetch_dividend_yields`로 불러 patch 경로 유지
- `recommendation_drift.py` — 추천 변화 판정(`compute_recommendation_drift`·`fold_into_portfolio_groups`). 프론트 `recommendationDrift.ts`와 **동일 로직 — 임계값 함께 맞출 것**
- `goal_portfolio_optimizer.py` — MVO(SLSQP). **배당 목표 사전검증은 `class_bounds` 그룹 예산도 반영 필수** — 종목 상한만 보면 SLSQP 전체 실패(빈 추천). 공분산·비중 반올림·기대 지표는 `goal_portfolio_weights.py` — 수익률은 주 마감일이 키인 원화 주간(`krw_series`)이라 **같은 주끼리** 맞춘다. 길이·순번으로 자르지 말 것. 주간 12개 미만 후보는 빠진다
- `goal_candidate_service.py` — 후보 관리(락). `pension_ineligibility_reason()`은 종목명 브랜드 휴리스틱 — 신규 ETF 브랜드는 `_KR_ETF_BRAND_PREFIXES`에 추가
- `goal_return_solver.py` — 역산 순수 함수 + `build_feasibility_preview`(마법사·nestlio 공유). **월 수익률은 `monthly_rate`(복리)만** — 프론트 `utils/savingsProjection.monthlyRate`와 같은 식이고, 필요 수익률은 CAGR과 비교되므로 `annual/12`(명목)로 풀면 안 된다
- `recommendation_universe.py` — 큐레이션 ETF 유니버스. `index_key_from_base_index`는 중복 분석·지수 분류 공용 — **복제 금지**
