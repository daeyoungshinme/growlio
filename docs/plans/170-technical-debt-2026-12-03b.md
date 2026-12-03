# 계획 170 — 기술부채 점검 (168·169 머지 후 첫 감사)

## Context
계획 169(#379)가 main에 머지된 직후 상태를 점검했다. 정상 동작이 막히는 결함은 없었다. 168(서버 평일 07:20~01:00)이 남긴 작은 틈 1건, 문구 잔여, 의존성 관리 2건을 정리한다.

**이상 없음(확인함)**: main CI 성공, 열린 PR 0, Dependabot 경보 0, npm audit 0건, ruff 0건, 남은 TODO 없음. 브랜치는 main으로 origin과 같다. 테스트·mypy는 로컬에서 다시 돌리지 않고 CI 결과로 판단했다.

**의심했다가 기각한 것(다시 올리지 않기)**
- `trigger_condition=BOTH` + 정액 적립이 주말에 거짓 "빠짐"을 만든다 → `is_dca_amount_mode`가 `SCHEDULE_ONLY` 프리셋만 인정해 불가능하다.
- 알림 폼 `isDirty`에 알림 시각·실행 시각이 없다 → "지금 계획 생성" 전용 판정이라 시각은 무관하다.
- 월간 잡·추매 보충·예수금 부족 알림이 주말에 걸린다 → 모두 평일에 보충된다.

## 배치 A — 0시대 정액 적립의 해외 몫이 서버 휴식에 걸려 만료된다 (소, 실버그)
- **원인**: `backend/app/services/rebalancing/plan_generation.py` `generate_pending_plan_for_alert`는 정액 매수 leg의 기한을 "장이 닫혔거나 대기 중 마감"일 때만 다음 개장으로 미룬다. 실행 시각 00:30 + 대기 60분이면 미국장은 열려 있어 기한이 01:30이 된다. 서버는 01:00 이후 깨우지 않아 07:20에 깨면 장이 닫혀 있고, leg는 EXPIRED가 되어 그달 해외 몫이 빠진다(만료 알림은 간다). 169는 화면 경고만 넣었다.
- **수정**
  1. 정액 US leg는 기한이 다음 01:00 KST(`scheduler_health_service.AWAKE_UNTIL_NEXT_DAY`)를 넘어도 다음 개장으로 미룬다. 판정은 `scheduler_health_service`에 작은 함수로 둔다(상수 옆, `now`·기한을 받는 순수 함수).
  2. 다음 개장으로 미룰 때 더하는 대기는 최대 60분으로 자른다. API는 120분까지 받으므로 겨울 23:30 + 120분 = 01:30으로 다시 걸린다. 이미 몇 시간 취소할 수 있던 주문이라 줄여도 문제없다. 화면 선택지 최대도 60분이다.
  3. 일반 AUTO는 그대로 둔다(밤사이 이월 금지 원칙).
- **프론트**: `frontend/src/constants/serverSchedule.ts` `autoExecutionTimeWarning`의 정액 문구를 "대기시간이 새벽 1시를 넘기면 해외 몫은 그날 밤 미국장이 열린 뒤 체결돼요"로 바꾼다.
- **테스트**: `test_dca_fixed_amount`에 00:30+60분 → 다음 개장, 23:40+10분 → 그대로, 대기 120분 → 60분 상한, 일반 AUTO 불변. 첫 케이스는 수정 전 코드에서 실패하는지 먼저 확인한다. `constants.serverSchedule.test.ts` 문구 갱신.

## 배치 B — 169 C4의 문구 잔여 (소)
- `notifications/email_templates/market_signal.py:53` 메일 본문 "매일 08:30 KST" → "평일 08:30 KST".
- `NotificationSettingsPage.tsx:39` `MARKET_SIGNAL_DIGEST` 라벨 "시장신호 매일 요약" → "시장신호 평일 요약".
- `utils/rebalancingAlertDescription.ts:24` DAILY 설명 "매일" → NOTIFY는 "평일", AUTO는 "거래일마다". 주말에는 서버가 쉬고 AUTO는 거래일에만 돈다.
- 선택지 라벨 "매일"(`rebalancingConfig`)과 코드 주석은 바꾸지 않는다.

## 배치 C — 의존성 관리 (별도 PR)
- **C1. cryptography 51**: `remaining-tasks.md` P2의 "다음 메이저가 나오면 검증" 조건에 걸렸다(현재 50.0.2, 상한 `<51`). 앱의 직접 사용처는 `credential_service.py`의 AESGCM 하나다. 변경 기록을 읽고 `pyproject.toml` 상한을 `<52`로 넓힌 뒤 `uv lock --upgrade-package cryptography`를 실행한다.
  - 확인: lock diff에서 firebase-admin·google-auth·pyjwt가 내려가지 않는지, 50으로 암호화한 **가짜** 값이 51에서 복호화되는지, 전체 테스트와 CI `docker-build`.
  - 상위 패키지가 막거나 다른 패키지가 내려가면 되돌리고 이유만 P2에 적는다.
- **C2. Capacitor 9**: 9.0.0이 나왔는데 `.github/dependabot.yml` npm 항목에 `@capacitor/*` major ignore가 없다. 패키지별 PR이 따로 열려 core 8과 섞인다. `react`·`vite`처럼 major ignore를 추가하고(gradle 쪽 주석의 "cap 업그레이드 때 함께" 방침과 같다), 업그레이드는 실기기가 필요한 P3-C(생체인증 교체)에 함께 적는다.
- 나머지 minor·patch는 주간 Dependabot에 맡긴다. yfinance 1.x·pandas 3·dateutil 3+·React 19·TypeScript 7은 기존 보류를 유지한다.

## 배치 D — 문서
- `docs/plans/170-technical-debt-2026-12-03b.md` 신설(이 계획과 결과), `docs/plans/README.md` 행 추가, 169 행 상태를 "머지(#379), 백업 실행 시각 확인 대기"로.
- `docs/remaining-tasks.md`: 완료 줄(169 머지·170), P2 cryptography 결과, P3-C에 Capacitor 9.
- `backend/CLAUDE.md`: `plan_generation` 항목에 정액 US leg의 01:00 규칙을 한 구절로 추가.

## 하지 않는 것
- 07:50 동기화 실패 시 재시도: 실동작 확인(P2)이 먼저다. 실패 로그가 보이면 같은 잡을 08:40에 한 번 더 돌린다(대상이 없으면 바로 끝난다).
- Actions 백업 간격 조정: 새 cron은 오늘 머지돼 아직 실행 기록이 없다. 3일 관찰이 먼저다.
- 실계좌·실기기 확인 항목(P1)과 사용자 결정 항목(P4).

## 검증
```bash
cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy app/ && uv run pytest --cov=app
cd frontend && npm run lint -- --max-warnings 0 && npm run format:check && npm run typecheck && npm run test
```
- 프론트 테스트는 대문자 경로 `D:\project\growlio\frontend`에서 실행한다.
- 실계좌 주문은 내지 않는다. 모델 변경·마이그레이션은 없다.

## 진행 순서
1. `fix/170-tech-debt` 브랜치: A → B → D 커밋, PR 1개.
2. `chore/170-deps` 브랜치: C1·C2 커밋, PR 1개(문제가 생기면 이것만 되돌린다).
3. 머지는 사용자가 한다.
4. **사용자 작업**: 168의 `backend/scripts/supabase_keepalive_cron.sql` 재실행이 아직이면 Supabase SQL Editor에서 실행한다. 실행 전까지는 예전 24시간 깨우기가 유지된다.

## 구현 결과 (2026-12-03)
- A·B·D는 `fix/170-tech-debt`, C는 `chore/170-deps` 브랜치로 PR을 나눴다. 마이그레이션은 없다.
- A: 새 테스트 2건(휴식에 걸린 기한, 대기 상한)이 수정 전 코드에서 실패하는 것을 확인했다. 판정은 "기한이 01:00~07:20 KST 안인지"(`in_nightly_rest`)로 했다. 기존 테스트 헬퍼는 실제 시각을 써서 새벽에 실행하면 흔들리므로 시각을 고정했다.
- 바뀌는 동작: 0시대에 정액 적립을 "지금 계획 생성"해 기한이 01:00을 넘어도 그날 밤 개장으로 미뤄진다. 장중이면 앱에서 바로 승인할 수 있다.
- C: cryptography만 바뀌었고, 50으로 암호화한 가짜 값 복호화와 RSA 서명을 확인했다.
- 백엔드: ruff·format·mypy 통과, 4,588 passed, 커버리지 94%. 프론트: lint·format·typecheck 통과, 2,426 passed.
- 하지 않은 확인: 실제 화면, 실계좌 체결, 운영 자격증명 복호화(배포 뒤 첫 동기화로 확인).
