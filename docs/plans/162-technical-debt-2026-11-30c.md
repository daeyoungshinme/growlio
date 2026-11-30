# 계획 162 — 기술부채 (계획 161 첫 감사, 2026-11-30)

## Context
계획 161(#360~#362)이 전부 머지됐고, 사용자 확인으로 마이그레이션 `ae1`도 공유 Supabase에 적용됐다. 161 diff를 다시 읽고 경계 조건을 직접 확인했다. **코드 결함은 0건**이고 문서 드리프트만 고친다. 다음 감사 때 같은 항목을 다시 파지 않도록 확인한 내용을 남긴다.

## 확인한 것 (결함 아님)
- **A `account_ids`**
  - `Query(max_length=50)`는 리스트 길이에 걸린다. 51개를 보내면 422가 나는 것을 테스트 클라이언트로 확인했다.
  - 삭제(비활성) 계좌 id가 섞여 와도 `active_accounts_stmt`가 걸러낸다.
  - 무효화는 SCAN 패턴(`portfolio_overview:{user}:*`)이 덮는다.
- **A 프론트 키** `["portfolio-overview","accounts",…]`
  - `portfolioOverviewBase` 무효화와 `useAnalysisState`의 무효화 감지 프리픽스에 포함된다.
  - persist는 두 번째 키가 `lite`·`all`인 것만 저장하므로 큰 응답이 localStorage에 쌓이지 않는다.
- **B `auto_enabled_at`**
  - 범위 전환(`switch_alert_scope`)은 AGGREGATE 행을 PER_ACCOUNT로 이어받는다. AUTO가 끊기지 않으므로 시각을 유지하는 것이 맞다.
  - 알림 재활성 경로는 `_apply_alert_fields` 하나뿐이다(`_alert_crud`는 환율·주가 알림 전용).
  - 테스트의 MagicMock 알림은 datetime이 아니어서 `created_at`으로 폴백한다.
- **B 과도기**: 161 배포 전에 이미 NOTIFY→AUTO로 바꾼 행은 값이 NULL이라 `created_at`으로 센다. 그래서 최대 7일 동안 거짓 경고가 남을 수 있다. 시간이 지나면 사라지므로 백필하지 않는다.
- **C `strict-origin`**: 앱에 Referer 경로에 의존하는 코드나 OAuth 흐름이 없다. Capacitor는 교차 출처 API여도 origin만 보낸다.

## 배치 D — 문서 드리프트
- `docs/plans/README.md`: 161 행을 "완료, ae1 적용됨"으로 바꾸고 162 행을 추가한다.
- `docs/remaining-tasks.md`
  - 완료 줄을 "161 머지·162 처리"로 바꾼다.
  - "ae1 운영 적용" 줄을 [x]로 바꾸고 날짜를 적는다.
  - "의도적으로 남긴 것"에 B 과도기 항목을 추가한다.

## 검증
문서만 바뀐다. pre-commit(trailing-whitespace·end-of-file)만 통과하면 된다.
