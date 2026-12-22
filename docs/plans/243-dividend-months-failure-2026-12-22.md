# 243. 배당월 조회 실패가 7일 동안 "배당월 없음"으로 굳던 문제 (240 첫 감사)

## 문제

`dividend/fetcher.fetch_ticker_dividend_info`는 배당월을 7일(`TTL_DIVIDEND_MONTHS`) 캐시한다. 그런데 `sync_fetch_dividend_months`가 Yahoo 장애(서킷 차단·예외)에도 "배당 이력 없음"과 같은 `[]`를 돌려줘, **한 번 실패하면 그 종목의 배당월이 7일 동안 비었다.** 읽을 때도 `"[]"`가 참이라 다시 조회하지 않는다.

배당월이 비면 월별 예상 배당(`plan_service._calc_monthly_projected`)과 배당이 적은 달 추천(`drip_service`)에서 그 종목의 연 배당이 통째로 빠진다(연간 합계 카드와 월별 합이 어긋난다). 운영 서버는 클라우드 IP라 Yahoo 차단·서킷 차단이 드물지 않다.

일반주·해외 종목엔 240 전부터 있던 문제다. 240에서 국내 ETF도 Yahoo 이력을 먼저 보게 됐지만, 실패하면 Naver 기준월(+1)로 채우므로 ETF는 나빠지지 않았다.

## 수정

- `sync_fetch_dividend_months` — 실패는 `None`, 정상 응답한 "이력 없음"은 지금처럼 `[]`
- `_fetch_from_network` — 실패했고 Naver 기준월로도 못 채웠으면 `months_failed`
- `fetch_ticker_dividend_info` — 그때만 빈 배당월을 10분(`TTL_DIVIDEND_NO_DIVIDEND_UNCERTAIN`, 장애 중 "배당 없음"과 같은 값) 캐시. 서킷이 반복 호출을 막으므로 짧게 둬도 Yahoo를 두드리지 않는다

## 확인만 한 것

- `calculator.calculate_position_dividend`는 아직 종목코드로 ETF를 판별한다(`is_korean_etf` — 239에서 상장 ETF의 92%를 놓친다고 확인). 일반주로 잘못 보면 "주당 연 분배금 × 수량", ETF면 "수익률 × 평가액"인데 둘 다 Naver의 연 분배금 기준이라 값이 거의 같고, 투자 수익률은 식이 같아진다(`dps/주당 원가` = `dps×수량/투자원금`). 고치지 않는다
- 기계 점검: TODO·FIXME 없음, 백엔드 테스트 경고 12건은 pandas 내부(`resample`)의 NumPy 지원 중단 경고 — 우리 코드 아님

## 테스트

- 예외·서킷 차단 → `None`(서킷 차단 땐 Yahoo를 부르지 않음)
- 실패 → 빈 배당월 10분, 정상 "이력 없음" → 7일, Yahoo 실패 + Naver 기준월 → 채운 값 7일
- 고치기 전 코드에서 새 테스트 3건 실패 확인
