# 계획186 — 배당 내역 종목 값을 종목코드로 통일 (+ 표시용 종목명)

## Context

184에서 이관한 P4 항목. 배당 내역의 `transactions.ticker`에 **거래 모달 경로는 종목명, 내역 탭 폼 경로는 종목코드**가 저장됐다. 그래서:

- 같은 종목 배당이 집계에서 둘로 갈린다. 월별 종목 실수령(`monthly_ticker_breakdown`)은 종목코드로 맞추므로, 이름으로 저장된 배당은 배당 탭 "이번 달 종목별"에 실수령으로 안 잡혔다. 종목별 합계는 보유 종목만 이름→코드로 정규화했다
- `(계좌, 종목, 날짜)` 중복 방지 인덱스(`uq_div_account_ticker_date`)가 이름 행과 코드 행을 다른 종목으로 본다

사용자 결정(2026-12-07): **종목코드로 저장하고 표시용 이름은 새 컬럼에 둔다.** 판 종목도 이름이 남는다.

## 변경

- **모델·마이그레이션 `dt1_dividend_ticker_name`**: `transactions.ticker_name String(200)` 추가. 데이터 보정은 그 계좌의 **현재 보유 종목**으로 확인되는 행만 한다. 이름 행은 코드로 바꾸고 이름은 `ticker_name`으로 옮긴다. 같은 날 코드 행이 이미 있으면 중복 인덱스에 걸리므로 건너뛴다. 코드 행은 이름만 채운다. 판 종목·계좌 미지정 행은 그대로 둔다(화면은 저장값 그대로)
- **서버 정규화 `services/dividend/ticker_label.resolve_dividend_ticker`**: 배당 생성·수정 때 ticker가 보유 종목 **이름**이면 코드로 바꾸고, 코드인데 이름이 없으면 보유 이름으로 채운다. 계좌 미지정이면 사용자의 활성 계좌 보유로 찾는다. 이름을 안 보내는 구버전 앱(이름을 ticker로 보냄)도 이 경로로 맞춰진다
- **수정 API**: `ticker_name`을 안 보내고 같은 종목을 다시 보내면 저장된 이름을 유지한다(판 종목 이름 보존). 종목이 바뀌면 이름을 새로 찾는다. `null`은 지움
- **프론트**: 두 입력 경로(거래 모달 `TransactionTickerField`·내역 탭 `TickerSearchField`)가 모두 `ticker`=코드·`ticker_name`=이름을 보낸다. 직접 친 값은 이름 없이 보내고 서버가 맞춘다. 내역 목록은 `txTickerLabel` — "삼성전자 (005930)", 이름이 없으면 저장값

## 하지 않는 것

- 두 입력 폼 통합(184에서 같이 보자고 적은 것): 저장 값이 같아져 차이가 화면 구성뿐이다. 통합은 이득이 작아 보류
- 판 종목 이름 행의 코드 보정: 보유에 없어 이름→코드를 확정할 근거가 없다(종목 검색 API로 추정하면 동명 종목 오매칭 위험)
- `_normalize_received_map_by_ticker`(종목별 합계의 이름→코드 정규화): 보정 못 한 옛 이름 행 때문에 유지

## 배포 순서

마이그레이션이 있다 — **코드 배포 전에** 운영 DB에 `dt1_dividend_ticker_name` 적용(루트 CLAUDE.md 절차). 새 코드가 `ticker_name` 컬럼을 읽으므로 순서가 바뀌면 거래 조회가 500이다.

## 검증

- 백엔드 ruff·format·mypy 통과, pytest 4744 통과, 커버리지 94.23%. 마이그레이션 SQL은 CI의 실 Postgres `upgrade → check → downgrade → upgrade`로 확인(로컬 DB 없음 — `.env`가 공유 Supabase)
- 프론트 lint·format·typecheck 통과, vitest 2467 통과
