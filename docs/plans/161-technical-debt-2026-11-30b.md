# 계획 161 — 기술부채 (계획 160 첫 감사, 2026-11-30)

## Context
계획 160(#356~#359)이 전부 머지됐고 아직 감사를 받지 않았다. 160 diff(`327dd578..2100da51`, 소스 약 20파일)를 직접 읽어 감사했다. 남은 문제는 세 가지다.
1. 160 C4가 "보유 종목으로 채우기"를 계좌 수만큼 병렬 요청하도록 바꿨다. 그런데 `/portfolio/overview`의 한도가 10/분이라 실패한다.
2. 160 B2가 "자동 실행 빠짐" 판정을 `created_at`부터 시작하게 했다. 그래서 NOTIFY 알림을 AUTO로 바꾼 경우는 여전히 거짓 경고가 뜬다. 사용자가 컬럼을 추가해 고치기로 결정했다.
3. 승인 토큰은 아직 Referer로 매번 서버에 간다. 지금은 사후 마스킹으로만 막고 있다.

`docs/plans/161-technical-debt-2026-11-30b.md`를 첫 커밋으로 만들고 README 인덱스에 행을 추가한다. PR은 main 기준 독립 3개(A·B·C)로 나눈다. 계획서·README·remaining-tasks는 A PR에만 넣는다.

## 배치 A — "보유 종목으로 채우기" 회귀 (프론트+백엔드)
- **문제**: `UnifiedPortfolioEditor.tsx:142-145`가 선택한 계좌마다 `portfolioOverviewQuery(id)`를 `Promise.all`로 보낸다.
  - `/portfolio/overview`는 `@limiter.limit("10/minute")`(`backend/app/api/v1/portfolio_analysis.py:46`)다. 계좌가 여럿이거나 연달아 누르면 429가 나고, "불러오지 못했습니다" 토스트가 뜬다.
  - 전체 선택이면 `[null]` → `exclude_out_of_total=True`라 합산 제외 계좌의 보유가 빠진다. 반면 분석은 `build_portfolio_overview` 기본값(제외 안 함)이라 포함한다. 채운 목표와 분석 대상이 어긋난다.
  - 계좌를 모두 해제하면 `ids=[]` → `fillFromHoldings(undefined)`가 되어 "동기화 후 다시 시도"라는 틀린 안내가 뜬다.
- **백엔드**: `/portfolio/overview`에 `account_ids: list[uuid.UUID] | None = Query(None)`(반복 파라미터)를 더한다. 기존 `account_id`는 그대로 둔다. 둘 다 오면 400. `build_portfolio_overview(account_ids=...)`는 이미 리스트를 받는다. 지정 조회는 합산 제외 계좌를 포함하고 캐시 suffix도 정렬된 id로 이미 나뉜다(`portfolio_overview_acct_suffix`). 활성·소유 필터는 `active_accounts_stmt(user_id)`가 한다. 테스트를 추가한다.
- **프론트**
  - `api/` overview 조회에 `fetchPortfolioOverviewForAccounts(ids)`를 추가한다.
  - `queryOptions.ts`에 `portfolioOverviewAccountsQuery(ids)`를 추가한다. 키는 `QUERY_KEYS`에 `portfolioOverviewBase` 프리픽스 아래로 두고 id를 정렬해 넣는다. 그래야 sync 무효화가 덮는다.
  - 편집기는 `Array.from(selectedAccountIds)`(전체 선택이면 전 계좌)로 **요청 1회**만 보낸다.
  - 빈 선택이면 조회하지 않고 "계좌를 먼저 선택해주세요"를 안내한다.
  - 테스트: `components.remaining.test.tsx`의 160 C4 케이스를 단일 요청·빈 선택·실패 토스트로 고친다.

## 배치 B — AUTO 전환 시각 (`auto_enabled_at`, 마이그레이션 있음)
- **문제**: `scheduler_health_service.missed_auto_run_days`는 `alert.created_at`부터 센다.
  - 오래된 NOTIFY 알림을 AUTO로 바꾸거나, 꺼진 알림을 다시 켜면 AUTO가 아니던 날도 "놓침"으로 센다. 최대 7일 동안 홈에 거짓 경고가 뜬다.
  - 실행 시각·스케줄을 바꾸면 지난 날짜도 새 시각 기준으로 판정된다.
- **모델**: `backend/app/models/alert.py` `RebalancingAlert`에 `auto_enabled_at: Mapped[datetime | None]`(`DateTime(timezone=True)`, nullable)을 추가한다.
- **마이그레이션**: `ae1_rebalancing_alert_auto_enabled_at`. 기존 행은 NULL로 두고 코드가 `created_at`으로 폴백한다. 그래서 백필은 없다.
- **기록**: 생성·수정이 모두 지나는 단일 지점인 `rebalancing_alerts.py` `_apply_alert_fields`에서 기록한다.
  - 저장 결과가 AUTO이고 다음 중 하나면 `datetime.now(UTC)`로 갱신한다.
    - 이전 상태가 AUTO가 아니었음(신규 포함)
    - 이전에 비활성이었음
    - `schedule_type`·`schedule_day_of_week`·`schedule_day_of_month`·`trigger_condition`·`auto_execution_time` 중 하나가 바뀜
  - 비교는 setattr 전에 한다.
- **판정**: `missed_auto_run_days`의 시작점을 `auto_enabled_at or created_at`으로 바꾼다. tz 보정은 기존 로직을 재사용한다.
- **테스트**
  - `test_scheduler_health.py`: `auto_enabled_at`이 우선함, None이면 `created_at`으로 폴백함.
  - 알림 라우트 테스트: NOTIFY→AUTO 전환·재활성·실행 시각 변경 때 갱신되고, 무관한 필드만 바꾸면 유지된다.
- **운영**: 코드 배포 **전에** 공유 Supabase에 `bootstrap_alembic.py && alembic upgrade head`를 수동으로 적용한다. 적용 대기 상태를 remaining-tasks에 적는다.

## 배치 C — 승인 토큰 Referer 원천 차단 (보안 강화, 소)
- **문제**: 메일 링크 페이지(`/rebalancing/plan-confirm?token=`)가 같은 출처 `/api`를 부를 때, 기본 정책(`strict-origin-when-cross-origin`)이 전체 URL을 Referer로 보낸다. Vercel은 이 요청을 Render로 그대로 넘긴다. 160은 이 값을 Sentry·로그에서 사후에 가렸을 뿐 전송 자체는 남아 있다. 앱 밖(Vercel·Render 엣지 로그)은 가릴 수 없다.
- **수정**
  - `frontend/vercel.json`의 `Referrer-Policy`를 `strict-origin`으로 바꾼다. 같은 출처에도 origin만 보낸다. 백엔드는 Referer를 쓰지 않는다(grep 확인).
  - `frontend/index.html`에 `<meta name="referrer" content="strict-origin">`도 추가한다. 이유는 PWA 서비스워커가 precache한 index.html로 응답하면 Vercel 헤더가 붙지 않기 때문이다.
  - 160의 스크럽은 이중 방어로 유지한다.
- **확인**: 구현 전에 OAuth·Supabase·외부 링크 중 Referer 경로에 의존하는 흐름이 있는지 grep한다. 있으면 `/rebalancing/plan-confirm` 소스 한정 헤더 규칙과 페이지 마운트 시 meta 주입으로 범위를 줄인다.

## 문서 (A PR에 포함)
- `docs/plans/README.md`: 160 행을 완료로 바꾸고 161 행을 추가한다.
- `docs/remaining-tasks.md`: 완료 줄에 160을 추가하고, 운영에 "ae1 운영 적용 대기"를 추가한다.
- `backend/CLAUDE.md`
  - `portfolio_analysis.py` 줄에 overview `account_ids` 반복 파라미터를 적는다.
  - `scheduler_health_service` 줄에 판정 시작점 `auto_enabled_at`을 적는다.
  - `sentry_options` 줄에 Referrer-Policy를 적는다.
- `frontend/CLAUDE.md`: `lib/sentry.ts` 줄에 Referrer 정책(meta·vercel 둘 다)을 한 줄로 보탠다.

## 하지 않음 (근거만 기록)
- 동명 포트폴리오의 표시 문구("A 외 1개"가 A·A일 수 있음): 횟수는 이미 정확하고 표시만의 문제다.
- 같은 포트폴리오의 계좌별 AUTO 알림 여러 개가 같은 날 한 번으로 세지는 것: 159 이전과 같은 동작이고 경고 문구 목적에 충분하다.
- 프론트 Sentry `extra`·`tags`·예외 메시지 스크럽: SDK가 URL을 넣지 않고, axios 오류 메시지에 경로가 없다.

## 검증
- 백엔드: `cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy app/ && uv run pytest --cov` (91% 게이트). B는 로컬 Docker DB에서 `uv run alembic upgrade head && uv run alembic check`까지 확인한다.
- 프론트: `D:\project\growlio\frontend`(대문자 드라이브)에서 `npm run lint -- --max-warnings 0 && npm run format:check && npm run typecheck && npm run test -- --coverage`
- 수동
  - 계좌 4개 이상을 고른 포트폴리오에서 "채우기"를 1분 안에 3번 눌러도 성공한다(네트워크 탭에서 요청 1건).
  - 전체 선택 포트폴리오에 합산 제외 계좌의 보유도 채워진다.
  - 오래된 NOTIFY 알림을 AUTO로 바꾸면 홈에 경고가 없다.
  - plan-confirm 페이지의 API 요청 Referer가 origin뿐이다(DevTools).
