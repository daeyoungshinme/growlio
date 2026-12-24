# 계획 263 — 안 쓰는 외부 API `GET /external/net-worth-history` 삭제 (2026-12-24)

## 배경

`docs/remaining-tasks.md` P4(212): nestlio 연동용으로 만든 `GET /external/net-worth-history`(최근 12개월 월별 총자산)를
growlio·nestlio 어디서도 부르지 않는다. 사용자 결정(2026-12-24): **삭제**.

## 확인

- growlio 저장소: 라우트(`api/v1/external.py`)와 그 테스트 외 참조 없음. 프론트 호출 없음
- nestlio 저장소(로컬 `D:/project/nestlio`): `net-worth-history`·`net_worth_history` 참조 없음

## 변경

- `api/v1/external.py`의 라우트와 모듈 docstring 설명 삭제, 쓰지 않게 된 `get_monthly_trend` import 정리
- `schemas/external.ExternalNetWorthPoint` 삭제
- `tests/test_external_nestlio_sync.py`의 `TestNetWorthHistory` 삭제

필요해지면 `get_monthly_trend`를 그대로 감싸 다시 만들 수 있다(월 키는 "YYYY-MM"으로 잘라 주던 것만 기억할 것).
