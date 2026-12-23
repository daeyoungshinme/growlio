# 252. 운영 서버가 키움을 부르지 않도록 기본값을 바꾼다

## 발견 (2026-12-23 운영 DB 읽기 전용 점검)

"해외 키움"(끝자리 5567) 계좌의 기록:

| 칸 | 값(KST) |
|---|---|
| `deposit_usd_synced_at` | 2026-12-23 15:30:03 (성공해야 찍힌다) |
| `last_synced_at` | 2026-12-23 15:30:03 |
| `last_sync_error` | 8050 "IP가 등록되지 않았습니다" |

- 같은 초에 성공과 실패가 함께 기록됐다. 한 프로세스 안에서는 계좌 락(`sync_lock_key`)이 같은 계좌의 동시 동기화를 막는다. 따라서 **두 서버가 15:30 정기 동기화(`asset_sync_intraday`)를 동시에 돌렸다**.
- 로컬 PC 서버(`SCHEDULER_SCOPE=broker`)는 같은 계좌를 그날 아침에도 성공했다. 8050을 받은 쪽은 등록되지 않은 IP, 즉 **운영 Render**다.
- 다른 키움 계좌 두 개는 16:19 로컬 재동기화로 오류가 지워져 보이지 않았을 뿐, 같은 일이 있었을 것으로 본다.
- 코드는 `KIWOOM_SYNC_ENABLED=false`면 `sync_accounts`에서 키움을 빼고 건너뛴 것으로만 기록한다(실패를 쓰지 않는다). 그러니 **render.yaml의 `false`가 운영에 적용되지 않은 상태**로 본다. 12/3(계획 172) 뒤 "Render 대시보드 반영 확인"이 미확인으로 남아 있었다.

영향: 운영이 키움 동기화·주문·취소·잔고 조회를 부른다.
- 동기화: 실패 기록이 남고 화면에 실패 배너가 뜬다.
- 키움 AUTO leg: 어느 서버가 먼저 잡느냐에 따라 FAILED가 될 수 있다(계획 173이 막으려던 상황). 지금 운영 DB에는 AUTO leg가 없어 실제 주문 실패는 없었다.
- 직접 주문: 사용자는 로컬 앱으로 주문해 왔다.

## 수정

- `Settings.kiwoom_sync_enabled`를 `bool | None = None`으로 바꾼다.
- 새 판정 `Settings.kiwoom_api_enabled`: 값이 있으면 그 값, **없으면 `APP_ENV != "production"`**. `broker_api_gate`는 이 판정만 읽는다.
  - 로컬 PC(`APP_ENV=development`)는 그대로 켜진다.
  - Render에 변수가 빠져 있어도 운영은 키움을 부르지 않는다.
- 기동 로그 `app_started`에 `kiwoom_api_enabled`를 남긴다. 운영에서 실제 값을 로그로 확인할 수 있다.
- 마이그레이션 없음.

## 확인할 것 (사용자)

- 배포 뒤 Render 로그 `app_started … kiwoom_api_enabled=False`
- 다음 평일 15:30 뒤 키움 계좌 `last_sync_error`에 8050이 다시 생기지 않는지
- Render 대시보드 Environment에 `KIWOOM_SYNC_ENABLED`가 있는지. 없으면 Blueprint 동기화가 안 된 것이니 render.yaml의 다른 변수도 함께 확인한다. 이 경우 `APP_ENV=production`이 들어 있어야 이 수정이 효과가 있다(기동 로그 `env=`로 확인).

## 같은 점검에서 본 것 (코드 변경 없음)

- 직접 주문 003490 70주 매도가 321,000원(32,100원의 자릿수 실수)으로 4번 실패했다(12/17·18·22·23). 지정가 칸은 이전 입력을 기억하지 않고 매번 현재가로 채워져, 직접 입력할 때 생긴 실수다. 12/23 10:13 실패는 계획 247 머지(10:06) 직후라 배포 전이다. 247이 배포된 뒤에는 주문 전에 막힌다.

## 테스트

`tests/test_broker_api_gate.py`
- 비움 + production → 끔, 비움 + development·test → 켬, 명시값 우선
- `KIWOOM_SYNC_ENABLED=false` 문자열 → False, 비움 → None
