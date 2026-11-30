# 계획 160 — 기술부채 (계획 159 첫 감사, 2026-11-30)

## Context
계획 159(#351~#355)가 전부 머지됐고 아직 감사를 받지 않았다. 백엔드·프론트·인프라 세 축으로 159 diff(`c03e7264..327dd578`)를 감사했고, 아래 항목은 모두 코드로 직접 확인했다. 가장 큰 문제는 159 A1(메일 링크 주문 승인 토큰 마스킹)이 structlog `http_request` 하나만 막았다는 점이다. 토큰이 새는 경로가 아직 다섯 개 남아 있다. 마이그레이션은 없다.

첫 커밋에서 `docs/plans/160-technical-debt-2026-11-30.md`를 만들고(이 계획 그대로) README 인덱스에 행을 추가한다. 159처럼 main 기준 독립 PR 4개로 나눈다. 계획서·README는 A PR에만 들어간다.

## 배치 A — 승인 토큰 잔여 노출 (보안, 최우선)
- **A1 uvicorn access log**: `backend/Dockerfile:21` CMD에 `--no-access-log`를 추가한다. 요청 로그는 이미 structlog `http_request`가 마스킹해서 남긴다. `render.yaml`에 dockerCommand 재정의가 있는지도 확인한다.
- **A2 예외 로그 path**: `backend/app/main.py`의 `kis_api_error_unhandled`·`unhandled_exception` 두 곳에서 `path=`를 `redact_url_path(...)`로 감싼다. 기존 유틸을 재사용한다.
- **A3 백엔드 Sentry Referer**: `backend/app/core/sentry_options.py`
  - `scrub_event`: `event.request.headers`의 referer에서 토큰을 가린다.
  - `scrub_span`: 문자열뿐 아니라 리스트 값도 처리한다. `http.request.header.referer`가 `[value]` 형태로 들어온다.
  - 정규식: `/plan-actions/<token>` 외에 `?token=` 쿼리도 가린다.
- **A4 프론트 Sentry**: `frontend/src/lib/sentry.ts` init에 다음 세 훅을 추가한다. 세 훅 모두 URL·이름·breadcrumb의 `token=` 쿼리와 `/plan-actions/<token>`을 가린다.
  - `beforeSend`
  - `beforeSendTransaction`: browserTracing pageload의 이름·URL에 `/rebalancing/plan-confirm?token=`이 그대로 담긴다.
  - `beforeBreadcrumb`: fetch·navigation breadcrumb용이다.
- 테스트
  - 백엔드: access log 설정 확인, 예외 핸들러 로그 마스킹, referer 헤더·리스트 span 속성 스크럽.
  - 프론트: 스크럽 함수 단위 테스트. 함수는 export해 테스트한다.

## 배치 B — 백엔드 회귀
- **B1 지수 그룹 제안 400**: `backend/app/api/v1/portfolios.py:61`이 `validate_owned_account_ids`를 기본값으로 불러, 159 이후 삭제(비활성)된 계좌 id에 400을 낸다. 삭제된 연결 계좌를 가진 포트폴리오는 "지수로 묶기"가 깨진다. 이 경로는 읽기 전용이라 소유 확인만 하고 비활성 계좌도 허용한다. update 경로의 `already_linked` 예외(`portfolio_crud_service.py:216`)와 같은 방식으로 인자를 넘긴다. 회귀 테스트를 추가한다.
- **B2 "자동 실행 빠짐" 오탐**: `backend/app/services/scheduler_health_service.py:150` `missed_auto_run_days`
  - 날짜 루프를 `max(window_start, alert.created_at)`에서 시작한다. 지금은 알림 생성 전 날짜까지 놓친 실행으로 센다.
  - 윈도 첫날처럼 일부만 창에 걸친 날은 판정하지 않는다. 지금은 창 밖 tick을 버린 채 "놓침"으로 판정한다.
  - `action_items_service.py:589`의 집계 키를 `portfolio.name`에서 portfolio id로 바꾼다. 이름이 같은 포트폴리오는 지금 카운트가 합쳐진다. 표시용 이름은 따로 들고 간다.
  - 테스트: 오늘 만든 AUTO 알림, 부분일, 동명 포트폴리오.

## 배치 C — 프론트 회귀
- **C1** `GoalCandidateManagerModal.tsx:140` `changeAssetClass`에 add·remove와 같은 `savedListReady` 가드를 넣는다. 지금은 옛 목록으로 저장돼 백엔드가 자동 추가한 ETF가 지워질 수 있다.
- **C2** `AnalysisPanel.tsx:126` 다른 보기에서 "리밸런싱 분석"으로 돌아오면 `trackView`와 `handleRebalancingAnalysis`가 사용 횟수를 두 번 센다. `next === "rebalancing"`일 때는 `trackView`를 건너뛴다. 테스트를 추가한다.
- **C3** `PerAccountRebalancingAlertList.tsx:94` 조건을 `isError && alertsRaw === undefined`로 바꾼다. 다른 두 빈 상태와 같은 규칙이다. 지금은 백그라운드 재조회가 실패하면 로드된 목록이 사라진다.
- **C4** `UnifiedPortfolioEditor.tsx:140` "보유 종목으로 채우기": `/portfolio/overview` 전체 조회는 합산 제외 계좌를 뺀다. 그래서 제외 계좌만 고르면 결과가 비고, "동기화 후 다시 시도"라는 틀린 안내가 뜬다.
  - 계좌 지정 조회(account_ids)를 지원하는 기존 쿼리가 있으면 그것으로 조회한다.
  - 없으면 세 경우의 안내를 나눈다: 필터 후 비었음(합산 제외 계좌는 채우기 대상 아님), 조회 실패, 실제로 보유 없음.
- **C5** `holdings.test.ts:22`·`components.rebalancing3.test.tsx:7`의 `toLocaleString()` 기대값을 `"ko-KR"`로 맞춘다. 지금은 로캘에 의존한다.

## 배치 D — 문서 드리프트
- `docs/plans/README.md` 158 행: "us1 운영 적용 대기·하트비트 환경 분리 후속"을 "us1 적용됨(2026-11-29)"으로 바꾼다. `158-…md:94` 배치 C 헤더도 같이 고친다.
- `docs/remaining-tasks.md`: 헤더 날짜를 갱신하고 완료 줄에 158·159를 추가한다. P4에 158 E1(CSV 내보내기)·E2(일반 부채)를 추가하고, E2는 "총자산 엔진 통합" 항목과 겹친다고 적는다.
- `frontend/CLAUDE.md`: `utils/usageTracking` 항목을 추가한다.
- 160 README 행 상태는 PR 번호가 나오면 갱신한다.

## 하지 않음 (계획서에 근거만 기록)
- usage 200개 상한의 SELECT→INSERT 경쟁: soft cap이라 그대로 둔다.
- 테스트 메일 버킷이 4xx도 차감되는 것: slowapi 구조상 그렇고 영향이 미미하다.
- `missed_auto_run_days` CPU 비용: 알림당 수십 ms 수준이다.
- `useTapToConfirm` 확인 후 3초 내 재발화: 159 이전 동작과 같다.
- 후보 ETF 지역 조회 await 중 ready 전환 시 탭 한 번 유실: 재탭하면 된다.
- Render 엣지 요청 로그의 경로: 앱 밖이라 손댈 수 없다.

## 검증
- 백엔드: `cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy app/ && uv run pytest --cov` (91% 게이트)
- 프론트: `D:\project\growlio\frontend`(대문자 드라이브)에서 `npm run lint -- --max-warnings 0 && npm run format:check && npm run typecheck && npm run test -- --coverage`
- A1: `docker build`로 이미지를 띄우고 토큰 경로 요청 시 stdout에 access log 줄이 없는지 확인한다. CI `docker-build` 스모크도 통과해야 한다.
- 수동: 지수 그룹이 있고 삭제 계좌가 연결된 포트폴리오에서 제안 조회 200, 오늘 만든 AUTO 알림에 홈 경고 없음.
