# 214. 비중 조정 › 전술에 SCHD(미국배당다우존스) 자산 추가

## Context

요청: 리밸런싱 › 비중 조정 › 전술의 국면별 비중표에 SCHD를 넣어 구성할 수 있는지 검토.

**결론: 가능하고 작은 작업이다.** 다우(DIA)를 같은 방식의 "선택 자산"으로 이미 넣어 두었고, SCHD의 지수 그룹(`US_DIV_DOWJONES100`)과 국내 대체 ETF 후보도 이미 있다. DB 마이그레이션은 없다(비중표가 JSONB).

지금은 SCHD가 "전술 외 종목"이라 제안 비중을 적용하면 목표에서 빠진다. 이 문제도 함께 해결된다.

### 효과 (기존 백테스트 함수로 실측, 2026-12-11까지, 매크로는 VIX 근사)

SCHD는 2011-10-20 상장이라 그 전은 VYM 수익률로 채웠다(겹치는 기간 일수익률 상관 SCHD–VYM 0.964, SCHD–SPY 0.87, SCHD–QQQ 0.70).

| 비중표 | 10년 CAGR / MDD / 샤프 | 20년 CAGR / MDD / 샤프 |
|---|---|---|
| 현재 기본 | 12.30 / 19.8 / 0.735 | 9.78 / 24.9 / 0.664 |
| S&P500 몫의 절반을 SCHD로 | 12.18 / 19.6 / 0.770 | 9.72 / 25.1 / 0.688 |
| S&P500 몫 전부를 SCHD로 | 12.04 / 19.4 / 0.797 | 9.65 / 25.3 / 0.707 |
| 중립·방어 국면의 S&P500만 SCHD로 | 11.71 / 19.6 / 0.711 | 9.50 / 25.4 / 0.654 |
| 중립 현금 10%p·방어 현금 20%p를 SCHD로 | 12.88 / 23.9 / 0.722 | 10.29 / **35.0** / 0.642 |

- SCHD는 **S&P500 몫을 나누는 용도**로는 무난하다. 수익은 거의 같고 샤프가 조금 오른다.
- **현금 대신 쓰면 방어가 약해진다.** SCHD 단독 20년 최대낙폭은 57%로 SPY(55%)와 비슷하다.
- 배당소득세(15%)와 종합과세는 백테스트에 없다. 배당이 많은 SCHD는 실제 성과가 표보다 조금 낮다.

## 결정 사항

- SCHD는 **기본 0%인 선택 자산**. 기본 비중표·프리셋 4개·국면 판정은 바꾸지 않고, 사용자가 비중표에 직접 입력한다. 개선 폭이 작아 SCHD 프리셋은 만들지 않는다.
- 자산 키 `SCHD` = `US_DIV_DOWJONES100` **지수 그룹** 비중. TIGER·ACE 등 국내 미국배당다우존스 ETF를 함께 묶어 전량 매도를 막는다.
- 나스닥/S&P 틸트는 SCHD를 건드리지 않고, 웅덩이 투입은 보유 비중대로 SCHD에도 나뉜다(DIA와 같음, 코드 변경 없음).
- 진단 탭 차트 지표(`TACTICAL_TICKERS`)에는 넣지 않는다 — 국면 판정에 쓰지 않는다.

## 변경 내용

### 백엔드 (`backend/app/services/tactical/`)

1. **`tactical_regime.py`** — `TACTICAL_ASSETS`(DIA 다음), `OPTIONAL_ASSETS`, `_ASSET_META`(`"Schwab US Dividend Equity ETF"`, `"NYSE"` — `recommendation_universe`의 SCHD 항목과 같은 값), `ASSET_LABELS`("미국배당다우존스"), `ASSET_GROUP_KEYS`, `DEFAULT_REGIME_WEIGHTS`(0.0)에 추가. 검증 오류 문구는 `TACTICAL_ASSETS`에서 생성. docstring 갱신.
   - 기존 저장 비중표는 `validate_regime_weights`가 누락 자산을 0으로 채워 그대로 동작한다.
2. **`tactical_apply.py`** — 그룹 생성·보존·분할 적용은 `ASSET_GROUP_KEYS`를 순회하므로 자동으로 따라온다. 한 가지만 보완:
   - SCHD가 전술 자산이 되면 단독 SCHD 항목의 "전술 외 종목은 목표에서 빠져요" 경고가 사라진다. SCHD 0%인 비중표를 적용하면 경고 없이 빠지므로, `groups_removed_on_apply`가 **비중 0%가 되는 단독 지수 자산(QQQ·SPY·DIA·SCHD)도** 돌려주게 한다.
3. **`tactical_backtest.py`**
   - `simulate`의 `has_dia` 분기를 선택 비교 자산 목록 `("DIA", "SCHD")` 처리로 일반화(시세 결측 오류, 비교선, `series` 키 `schd`).
   - SCHD 비중이 있을 때만 SCHD·VYM 시세를 받는다(기본 화면의 조회량·비교선은 그대로).
   - 순수 함수로 SCHD 상장 전 구간 종가를 합성: SCHD 실제 수익률 → VYM → SPY 순. **합성 없이 넣으면 `dropna()`가 20년 백테스트를 2011년 이후로 조용히 잘라낸다.**
   - `assumptions`에 "SCHD 상장(2011-10) 전은 VYM 수익률로 대체"를 표시. VYM을 못 받으면 SPY로 대체했다고 안내하고 `degraded`로 짧게 캐시.
   - `utils/cache_keys.py`의 `_TACTICAL_BACKTEST_VERSION`을 v6으로 올리고 docstring 이력 추가.
4. `api/v1/tactical.py`의 백테스트 docstring 갱신.

### 프론트엔드 (`frontend/src/`)

1. **`api/tactical.ts`** — `TacticalAsset`에 `"SCHD"`, 백테스트 `series`에 `schd?`, 주석 갱신.
2. **`components/rebalancing/tacticalLabels.ts`** — `TACTICAL_ASSETS`·`OPTIONAL_ASSETS`·`INDEX_GROUP_ASSETS`·`ASSET_LABEL`(백엔드와 같은 문구), `toChartSeries`에 "SCHD 보유".
3. **`TacticalWeightsEditor.tsx`** — `INPUT_LABEL` "미국배당(SCHD)", 입력칸이 7개가 되므로 그리드를 `grid-cols-3 sm:grid-cols-4`로. 중립·방어 국면에 SCHD 비중이 있으면 "SCHD도 주식이라 하락장에서 S&P500만큼 떨어질 수 있어요. 현금 대신 쓰면 방어 효과가 줄어요." 안내.
4. **`TacticalApplyConfirmModal.tsx`** — 단독 종목도 포함하도록 "그룹은" 문구 조정.
5. 비중 비교표·적용 버튼·기타 종목 합계는 공용 상수를 써서 자동 반영(주석만 갱신). 옛 캐시 응답은 `?? 0` 처리가 있어 `PERSIST_CACHE_BUSTER`는 올리지 않는다.

### 문서

`docs/plans/214-tactical-schd-2026-12-12.md`(이 계획) + `docs/plans/README.md` 행 추가. `backend/app/services/CLAUDE.md` 전술 항목에 SCHD와 "상장 전은 VYM 대체" 함정 한 줄.

## 동작 변화 (배포 후 알아둘 점)

- 전술을 켠 포트폴리오에 SCHD가 이미 있으면 "기타 종목"이 아니라 "미국배당다우존스" 행으로 보인다. 다른 전술 외 종목이 없으면 "절반 먼저 적용"도 가능해진다.
- 그런 포트폴리오에서 비중표의 SCHD가 0%면 홈 "지금 할 일"에 비중 적용 안내가 새로 뜰 수 있다. 비중표에 SCHD를 입력하면 해소된다. 주문은 자동으로 나가지 않는다.
- 프론트가 백엔드보다 먼저 배포되면 그사이 비중표 저장이 422로 실패한다(잠깐, 데이터 손상 없음).

## 검증

- **백엔드 테스트** (`tests/test_tactical_allocation.py`, `tests/test_plan110_money_safety.py`)
  - SCHD 비중표 저장, SCHD 없는 옛 비중표는 0으로 채움, 틸트 시 SCHD 유지
  - 기존 `US_DIV_DOWJONES100` 그룹 보존, 새 그룹 생성 시 국내 ETF 멤버·대체 종목 포함
  - 단독 SCHD가 0%가 되면 경고 목록에 포함
  - 백테스트: 상장 전 구간이 VYM으로 채워져 시작일이 잘리지 않음, VYM 결측 시 SPY 대체 + degraded, SCHD 0%면 시세를 받지 않음
  - `test_other_index_group_is_not_tactical`은 지금 SCHD를 예로 쓰므로 다른 지수(`US_PHLX_SEMI`)로 교체. 자산 dict 전체를 비교하는 기존 기대값에 SCHD 0 추가
- **프론트 테스트**: 편집기에서 SCHD 입력·저장·안내 문구, 비교 행 표시, `toChartSeries`의 SCHD 열. `Record<TacticalAsset>` 픽스처에 SCHD 추가
- **전체**: 루트 CLAUDE.md의 ruff·mypy·pytest, eslint·prettier·typecheck·vitest(대문자 `D:\` 경로에서 실행)
- **실데이터**: "S&P500 몫의 절반을 SCHD로" 비중표로 `run_tactical_backtest`를 10·20년 실행해 위 표와 비슷한지, 20년 시작일이 2006년인지 확인
- **화면**: 개발 서버에서 비중표 입력칸 배치(모바일 390px·데스크톱)와 20년 백테스트 표시 확인. 로컬 `.env`가 운영 DB를 가리킬 수 있으므로 실제 포트폴리오에 저장·적용은 하지 않는다
