# 257. 해외 시장 조회 실패 시 저장된 시장을 먼저 쓴다

## 배경

키움·토스·메리츠는 해외 종목의 거래소를 확정하지 못해 `"US"` 센티널로 준다. `providers/_overseas_name_enrichment`가 Yahoo로 거래소를 찾고, **실패하면 바로 NASDAQ**으로 채운다.
- 찾은 값은 메모리 캐시(7일)에만 있다. 서버를 다시 켜면 사라진다. 로컬 PC 서버는 자주 다시 켠다.
- 그래서 Yahoo 조회가 실패한 날마다 NYSE 종목이 하루씩 NASDAQ으로 저장된다. 2026-12-21 키움 SPYG(평소 NYSE)가 그랬다.

이 하루짜리 흔들림이 세 곳에서 문제를 냈고, 각각 따로 막았다.
- 234: 매도 추정에 가짜 전량 매도·재매수가 생겼다.
- 251: 드리프트 반복 억제 키가 바뀌었다.
- 256: 리밸런싱 분석이 같은 종목을 전량 매수와 전량 매도로 갈랐다.

이번에는 원인 쪽을 막는다.

## 수정

- `known_overseas_markets(db, user_id, tickers)`: 같은 사용자의 현재 보유(`snapshot_id IS NULL`, 모든 계좌)에서 종목별 미국 시장(NYSE·NASDAQ·AMEX)을 읽는다. 가장 많이 나온 값을 쓴다. 조회가 실패하면 빈 결과로 둔다(동기화를 막지 않는다).
- `enrich_overseas_positions(..., db=, user_id=)`의 순서: Yahoo 결과 → 저장된 시장 → NASDAQ.
  - Yahoo가 성공하면 저장값은 읽지도 않는다. 잘못 저장된 값이 굳지 않게 하기 위해서다.
  - 저장값 조회는 시장을 못 찾은 종목이 있을 때만 한다.
- 키움·토스·메리츠 provider가 `db`·`account.user_id`를 넘긴다. KIS는 거래소별로 조회해 시장이 확정돼 오므로 해당 없다.
- 폴백 로그 `overseas_market_fallback`에 `source=stored|default`를 남긴다.
- 마이그레이션 없음.

## 한계

- 처음 보유하는 종목은 저장값이 없어 여전히 NASDAQ 폴백이다. 이전과 같다.
- 첫날 폴백으로 NASDAQ이 저장되면, 다음에 Yahoo가 성공할 때까지 그 값이 쓰인다. 하루씩 흔들리던 것보다는 낫다.

## 테스트

`tests/test_overseas_name_enrichment.py::TestStoredMarketFallback`
- 사용자 사례(조회 실패 + 저장 NYSE → NYSE)
- 여러 값이면 최빈값
- 조회 성공이 우선(저장값 조회 안 함)
- 저장값 없음 → NASDAQ
- 저장값 조회 실패 → NASDAQ
