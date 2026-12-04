# 계획 173 — 기술부채 점검 (#387·#388 머지 후 첫 감사)

## Context
171 이후 main에 들어온 것은 #387(투자현황 동기화 실패 표시 + 운영 서버 키움 동기화 건너뛰기, 브랜치명만 172·계획서 없음)과 #388(CLAUDE.md 디렉터리별 분리)이다. main CI 성공, 열린 PR 0건, Dependabot 경보 0건, TODO 주석 0건.

#387은 운영(Render, `KIWOOM_SYNC_ENABLED=false`)에서 키움 **동기화**만 막았다. **주문·취소·잔고·달러 조회·키 확인은 그대로 키움을 부른다**(backend/CLAUDE.md에 "주문·실시간 잔고는 막지 않는다"로 명시). 그런데 로컬 PC 서버도 같은 DB로 스케줄러를 무조건 돌린다(`main.py` `init_scheduler()`). 그래서 1분 매수 잡에서 키움 AUTO leg를 운영이 먼저 잡으면 8050(IP 미등록)으로 FAILED가 되고, 실패 메일·푸시와 Sentry 여러 건(`kiwoom_*_failed`, `rebalancing_plan_leg_execute_failed`)이 남는다. 로컬이 먼저 잡으면 성공한다. 즉 결과가 어느 서버가 먼저 잡느냐에 달려 있다.

**사용자 결정(2026-12-04)**: 운영 서버는 키움 주문도 하지 않는다. 키움 leg는 로컬 PC 서버만 실행하고, 운영에서 시도하면 "로컬 PC에서 실행" 안내를 보인다.

#388 문서 분리로 새로 깨진 참조는 없다. 하위 CLAUDE.md 파일 목록도 실제 디렉터리와 모두 일치한다. 분리 전부터 있던 작은 참조 오류 3건만 남아 있다.

## 배치 A — 운영 서버의 키움 API 호출 전면 차단 (중, 실버그)
판정은 기존 `asset_service.is_sync_paused(account)`를 그대로 쓴다(환경변수 이름은 Render에 이미 등록돼 있으므로 바꾸지 않는다). 의미가 "동기화"보다 넓어지므로 `is_broker_api_paused`로 이름을 바꾸고, 옛 이름은 남기지 않는다(호출부 3곳 + 새 호출부). 응답 필드 `sync_paused`는 프론트 호환을 위해 이름을 유지하고 주석만 넓힌다.

- **A1 AUTO 매수 leg**: `plan_execution._run_due_buy_leg`에서 **장 마감 만료 분기 뒤, 시장 게이트·달러 조회·claim 앞**에서 plan 실행 계좌(주문 그룹 계좌 포함)에 paused 계좌가 있으면 `False`를 반환해 PENDING으로 둔다. 로컬 서버가 집어 실행한다. 로컬 PC가 꺼져 있으면 운영이 기존 경로대로 장 마감 후 EXPIRED 처리하고 만료 알림을 보낸다. 이 경우 만료 알림 문구에 "키움 계좌는 로컬 PC 서버가 켜져 있어야 실행돼요"를 덧붙인다(`_notify_buy_leg_expired`에 플래그 전달).
- **A2 환전 대기 재확인**: `plan_fx_wait.recheck_fx_waiting_legs`의 leg 루프에서 paused 계좌 leg는 건너뛴다(달러 조회 8050 → Sentry 30분 반복 방지).
- **A3 즉시 승인(메일 매도 승인·앱 즉시 매수)**: `_approve_leg_now`에서 `_lock_and_claim` **전에** 확인하고, paused면 `ConflictError("키움 계좌 주문은 로컬 PC에서 승인해 주세요")`. leg가 소비되지 않아 로컬 앱에서 다시 승인할 수 있다.
- **A4 수동 주문**: `execution_service.execute_rebalancing` 진입부에서 `_group_orders_by_account` 결과의 계좌를 가볍게 조회하고, paused 계좌가 있으면 주문을 하나도 내기 전에 `ConflictError`(부분 실행 방지). AUTO는 A1에서 이미 걸러져 여기 오지 않는다.
- **A5 미체결 취소**: `order_cancel_service`에서 토큰 발급 전에 확인 → `ConflictError`. 지금은 토큰 실패가 except 밖이라 500으로 나간다.
- **A6 실시간 잔고**: `broker_balance_service`의 단건은 `ConflictError`, `-all`은 해당 계좌에 기존 `error` 필드로 안내 문구를 넣고 호출을 생략한다.
- **A7 키 확인**: `POST /assets/verify-kiwoom-credentials`는 paused 서버에서 호출하지 않고 `{valid:false, message:"이 서버에서는 키움 키를 확인할 수 없어요. 로컬 PC에서 확인해 주세요"}`를 돌려준다. 지금은 IP 문제가 "자격증명이 잘못되었습니다"로 안내된다.
- **A8 프론트 사전 차단**: 리밸런싱 실행 모달에서 대상 계좌가 `sync_paused`면 주문 버튼 대신 `SYNC_PAUSED_MESSAGE` 계열 안내를 보인다(409를 받기 전에 막음). 그 밖의 경로(취소·승인·잔고)는 서버 409 문구를 기존 오류 토스트로 보여 주므로 추가 UI는 만들지 않는다. `SYNC_PAUSED_MESSAGE`는 "동기화·주문"을 포괄하도록 문구를 다듬는다.

테스트(백엔드, 각 경로에 paused/비paused 한 쌍):
- A1: paused 계좌 leg는 claim·`execute_rebalancing` 호출 없이 PENDING, 장 마감 뒤엔 EXPIRED와 안내 문구
- A3: claim 전에 409, `token_consumed_at` 그대로
- A4: 여러 계좌 중 하나만 paused여도 주문 0건으로 409
- A2·A5·A6·A7: 키움 클라이언트를 부르지 않음
- 기존 테스트는 `kiwoom_sync_enabled=True` 기본값이라 영향이 없어야 한다

## 배치 B — 프론트 동기화 훅 소결함 (소)
- **B1** `hooks/useSyncAccounts.ts`: 요청 계좌가 **전부** paused로 걸러지면 지금은 `run()`이 false를 돌려줘 "동기화 후 다시 분석"(RebalancingAccountSyncSection·RebalancingResultSection·RebalancingTable)이 아무 일도 하지 않는다. 이 경우 동기화할 것이 없을 뿐 실패는 아니므로 true를 돌려줘 재분석이 진행되게 한다(`total: 0, failed: 0, skipped: n`).
- **B2** 같은 훅: paused 판정이 `getQueryData` 캐시에 의존해, 캐시가 비었거나 배포 전 persist 캐시(필드 없음)면 키움에 409를 보내 "실패"로 센다 → `queryClient.ensureQueryData(accountsQuery)`로 바꾼다.
- **B3** `RebalancingAccountSyncSection`: 키움 계좌가 표시 없이 기본 선택된다 → paused 계좌는 "로컬 PC에서만" 표시와 함께 기본 해제.
- **B4** `useSyncAllWatcher`: 실패가 있는 완료 분기에서도 건너뛴 키움 수를 덧붙인다(성공 분기와 같은 문구 규칙).
- 테스트: `hooks.useSyncAccounts.test.tsx`(전부 paused → true, 캐시 없음 → 조회 후 거름), `hooks.useSyncAllWatcher.test.ts`(실패+skipped 문구), 섹션 컴포넌트 기본 선택.

## 배치 C — 문서
- `backend/CLAUDE.md` Environment의 `KIWOOM_SYNC_ENABLED` 줄: "주문·실시간 잔고는 막지 않는다" → 동기화·주문·취소·잔고·키 확인 전부 차단하고 키움 AUTO leg는 로컬 서버만 실행한다고 정정. 판정 함수 이름 갱신.
- `backend/app/services/rebalancing/CLAUDE.md` `plan_execution.py` 줄에 함정 한 줄: paused 계좌 leg는 만료 분기 **뒤**에서 건너뛴다(앞에 두면 로컬이 꺼진 날 운영이 만료·알림도 안 함).
- `frontend/src/hooks/CLAUDE.md` `useSyncAccounts` 줄: paused 계좌를 빼고, 전부 빠지면 성공으로 본다.
- 분리 전부터 있던 참조 오류: `frontend/src/components/settings/RebalancingAlertSummaryCard.tsx:11`의 "frontend/CLAUDE.md '다른 설정' 패턴"(해당 섹션 없음 → 실제 규칙 "설정 탭엔 요약 + 딥링크만"으로), 루트 `CLAUDE.md`의 "스냅샷 패턴 → backend/CLAUDE.md"(섹션 없음 → "데이터 모델"), `scripts/assert_local_db.py` → `backend/scripts/assert_local_db.py`.
- `docs/plans/173-technical-debt-2026-12-04.md` 신설(이 계획 + 결과). `docs/plans/README.md`에 172(#387, 계획서 없이 처리 — 한 줄 기록)와 173 행 추가, 171 상태를 머지로. `docs/remaining-tasks.md` 완료 줄 갱신.
- 메모리: 키움 IP 메모리에 "운영은 주문도 차단(173)" 반영, 173 기록과 인덱스 한 줄.

## 하지 않는 것
- **로컬 서버 스케줄러 끄기·분리**: 로컬 스케줄러가 키움을 동기화·실행하는 유일한 경로라 유지한다. 운영과 중복 실행되는 다른 잡은 기존 선점(`claim_durable`·leg 락)이 막는다.
- **AUTO 게이트(`SyncRequiredAfterExecution`·`SnapshotTooStale`)**: 키움 주문과 동기화를 같은 로컬 서버가 하게 되면 대부분 풀린다. 로컬 PC가 5일 넘게 꺼져 있을 때의 경고는 정확한 경고라 유지한다.
- 고정 IP 프록시(Lightsail)·Render Dedicated IP: 사용자 보류 결정 유지.
- sync-all의 이전 `done` 상태를 첫 폴링이 읽을 수 있는 경합: 근거가 약하고 TTL 안에서만 생겨 이번에는 기록만 한다.
- `docs/plans/` 옛 계획서의 섹션 참조: 당시 기록이라 고치지 않는다.

## 진행 순서
1. 개발 서버(8000·5173)가 떠 있는지 확인한다. 떠 있으면 의존성 동기화는 스크래치 가상환경으로 한다(171 사고). main에서 `fix/173-tech-debt` 브랜치를 만든다.
2. A(테스트 먼저) → B → C 순서로 커밋하고 PR 1개를 연다. 머지는 사용자가 한다.
3. 배포 뒤 확인(사용자): Render 환경변수 `KIWOOM_SYNC_ENABLED=false` 반영 여부, 다음 키움 AUTO leg가 로컬 서버에서 실행되는지.

## 검증
```bash
cd backend && uv run pytest tests/test_plan_execution*.py tests/test_execution_service*.py tests/test_order_cancel*.py tests/test_broker_balance*.py tests/test_asset_service_extended.py tests/test_sync_all_service.py
cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy app/ && uv run pytest --cov=app   # 91% 게이트
cd D:/project/growlio/frontend && npm run lint -- --max-warnings 0 && npm run format:check && npm run typecheck && npm run test
```
- vitest는 대문자 드라이브 경로(`D:\project\growlio\frontend`)에서 실행한다.
- 모델 변경·마이그레이션 없음. 실계좌 주문 없음(차단 경로는 mock으로만 검증).

## 구현 결과 (2026-12-04)
- 판정은 새 모듈 `accounts/broker_api_gate.py`로 모았다(`is_sync_paused` → `is_broker_api_paused`). 차단이 꺼진 서버(로컬·테스트 기본값)는 계좌 속성도 DB도 보지 않는다.
- A1~A7은 계획대로 구현했다. A4 계좌 묶음 판정은 `user_id`로 한정했다(남의 계좌 id로 키움 여부를 알 수 없게).
- A8은 실행 모달에서 주문 대상 계좌가 `sync_paused`면 "주문 확인" 버튼을 막고 계좌 이름을 알린다. 주문 대상이 아닌 키움 계좌는 막지 않는다.
- B1~B4는 계획대로 구현했다. B3은 기본 해제가 아니라 **선택 불가**(체크박스 비활성 + "로컬 PC에서만")로 했다 — 골라도 동기화되지 않기 때문이다.
- 백엔드: ruff·format·mypy 통과, 4,608 passed(13 skipped), 커버리지 94%. 새 테스트 `tests/test_broker_api_gate.py` 13건.
- 프론트: 변경 영역 테스트 통과(동기화 훅·감시 훅·실행 모달·동기화 섹션 새 테스트 포함). 전체 결과는 PR CI로 확인.
- 개발 서버(8000·5173)가 떠 있어 `uv sync`·`npm ci`는 하지 않았다(lock 변경 없음, `uv run --no-sync`로 검증).
- 모델 변경·마이그레이션 없음. 실계좌 주문 없음.
