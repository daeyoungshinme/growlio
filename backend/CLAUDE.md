# Backend CLAUDE.md

> 파일 목록은 **한 줄 요약 + 코드만 봐선 모르는 함정**만 적는다. 설계 경위·변경 이력은 `docs/plans/`와 git log에 있다 — 여기에 다시 쓰지 말 것.

## Commands

```bash
cd backend && uv sync --extra dev                     # 설치 (uv.lock 기준, = make install-backend)
cd backend && uv run uvicorn app.main:app --reload    # 서버 localhost:8000, Swagger /docs (APP_ENV=development)

# DB
cd backend && uv run alembic upgrade head
cd backend && uv run alembic revision --autogenerate -m "description"
cd backend && uv run alembic downgrade -1
cd backend && uv run alembic current / history --verbose

# Tests (pytest-asyncio, asyncio_mode="auto")
cd backend && uv run pytest
cd backend && uv run pytest tests/test_asset_service.py -v
cd backend && uv run pytest -k "test_name" -x --tb=short
cd backend && uv run pytest --cov=app --cov-report=term-missing   # CI 게이트

# Lint & Type
cd backend && uv run ruff check .    # E/F/I/UP/B/SIM/C90/ASYNC/PT/PLE/RUF100, E712·B008·SIM108·PT001 제외, max-complexity 15
cd backend && uv run mypy app/
```

- **RUF100**: 불필요한 `# noqa`도 오류 — 필요 없어진 noqa는 지운다.
- **mypy `platform = "linux"` 고정**: CI(Linux)와 로컬(Windows)의 `sys.platform` stub 분기 차이 방지.
- **pyproject 의존성에 extras 표기(`pkg[extra]`) 금지**: Dependabot(uv)이 `No update possible`로 조용히 건너뛰어 영영 갱신되지 않는다. extra가 끌어오는 패키지를 직접 나열한다(`uvicorn[standard]` 등을 이렇게 풀어 둠).

### Alembic 주의

- autogenerate는 `app/models/__init__.py`에 모델 import가 있어야 인식한다(`env.py`는 `import app.models`로 패키지만 읽는다).
- `env.py`의 `include_name`이 비교 대상을 growlio 테이블로 한정한다(nestlio와 `public` 공유 — 필터 없으면 nestlio 테이블 드롭 제안). 그래서 **모델에서 지운 테이블의 드롭은 autogenerate가 못 잡으니 직접 쓴다.**
- 인덱스는 모델 `__table_args__`에도 선언 — 마이그레이션에만 있으면 다음 autogenerate가 드롭을 제안한다.
- 버전 포인터는 `alembic_version`이 아니라 **`growlio_alembic_version`**(`env.py`의 `VERSION_TABLE`). 기본 테이블을 쓰면 nestlio와 리비전을 덮어써 `Can't locate revision ...`. 이 테이블이 없는 기존 DB는 `upgrade head` 전에 `python scripts/bootstrap_alembic.py` 1회(멱등) — 운영 수동 절차도 이 순서(루트 CLAUDE.md). `public.alembic_version`(nestlio)은 건드리지 않는다.
- 운영 이미지(`backend/Dockerfile`)는 의존성만 설치하고 프로젝트는 설치하지 않는다(`--no-install-project`). `scripts/*`의 `import app`은 `ENV PYTHONPATH=/app`에 의존하므로 이 줄을 지우면 이미지에서 스크립트가 `ModuleNotFoundError`로 실패한다. CI `docker-build` 잡이 scripts/ 작업 경로 import로 이를 확인한다.

### Tests 주의

- 실제 DB 없이 mocked `AsyncSession`(`tests/conftest.py`). 환경변수(`KIS_CRED_ENCRYPTION_KEY` 등)도 conftest가 override — `.env` 없이 실행 가능.
- `conftest.py`가 외부 DNS 조회를 막고 시도한 테스트를 실패시킨다 → 해당 호출을 mock. `settings.fred_api_key`도 비운다. `curl_cffi`(yfinance)는 안 걸리니 직접 mock.
- 예외: `@pytest.mark.db`(`tests/test_real_db_upserts.py`)는 `GROWLIO_TEST_DATABASE_URL`이 있을 때만 실 Postgres에 붙는다(CI는 서비스 컨테이너, 로컬은 skip). `DATABASE_URL`로 바꾸지 말 것 — 로컬 `.env`가 공유 Supabase를 가리킬 수 있다. ON CONFLICT·제약 이름·타입 캐스트처럼 mock으로 못 잡는 SQL은 여기에 추가.
- 주요 fixtures: `mock_db`, `mock_cache`(in-memory get/set/setex), `make_account`, `make_user_settings`.
- API 라우트 테스트 공용 헬퍼: `tests/api_helpers.py`(`make_user`·`make_mock_db`·`setup_app`). 구성이 다르면 로컬 헬퍼를 둔다.
- **Windows**: 전체 실행이 `N passed` 후 exit `-1073741819`(0xC0000005)로 끝나는 건 네이티브 확장 teardown 이슈 — 테스트 실패 아님. 판정은 `N passed` 출력과 CI 기준.
- 테스트 목록: `uv run pytest --collect-only -q`.

### Environment (`backend/.env`, `.env.example` 참고)

키 목록은 `.env.example`, 튜닝값은 `app/core/config.py` `Settings`. 함정만:

- `APP_ENV=development`여야 `/docs`가 열린다.
- `KIWOOM_SYNC_ENABLED=false`(운영 `render.yaml`, **비우면 `APP_ENV=production`만 꺼진다** — 판정은 `settings.kiwoom_api_enabled`, 필드를 직접 읽지 말 것. 실제 값은 기동 로그 `app_started kiwoom_api_enabled`) — 키움은 등록 IP만 허용(8050)하는데 Render는 고정 IP가 없어 **키움은 로컬 PC 서버만 부른다**(동기화·주문·승인·취소·실시간 잔고·키 확인 전부). 판정은 `accounts/broker_api_gate`, 화면엔 계좌 응답 `sync_paused`. 로컬 서버도 같은 DB로 스케줄러를 돌리므로 **키움 AUTO leg와 운영에서 승인한 키움 leg(`APPROVED`)는 로컬 서버가 실행**한다 — 새로 키움을 부르는 경로도 게이트를 거칠 것
- `SCHEDULER_SCOPE=broker` — **운영 DB를 가리키는 로컬 서버는 반드시**. 기본값 `all`이면 알림·리포트 잡까지 돌아 중복 발송된다(선점 키에 `APP_ENV` 접두사가 붙어 두 서버가 서로를 못 막는다). `broker`는 `scheduler.BROKER_SCOPE_JOB_IDS`만 등록하고 정기 동기화도 키움 계좌만
- `DATABASE_URL` — Supabase면 **Transaction Pooler(6543)** 권장. Session Pooler(5432)는 프로젝트 전체 동시 연결 15개를 공유해 좀비 `uvicorn --reload` 하나로도 `EMAXCONNSESSION`
- `MIGRATION_DATABASE_URL` — Supabase 마이그레이션용 (로컬 Docker는 `DATABASE_URL`과 동일)
- `KIS_CRED_ENCRYPTION_KEY` — 64자 hex. KIS/키움/토스/메리츠 자격증명 AES-256 키
- 이메일은 Resend HTTP API(클라우드 SMTP 포트 차단 회피). `FIREBASE_CREDENTIALS_JSON`은 한 줄 JSON

---

## Architecture (`backend/app/`)

### 데이터 모델 (핵심만 — 전체는 `app/models/`)

- `AssetAccount` — 계좌 마스터. `asset_type`(`app/enums.py` `AssetType`) × `data_source`(MANUAL/KIS_API/KIWOOM_API/TOSS_API/MERITZ_API) 조합으로 동작 결정. 토스·메리츠 자격증명은 AES-256, 모의투자 없음(메리츠 계좌번호는 표시용 — 앱키에 계좌가 묶임). ISA 필드(`isa_open_date`/`isa_type`/`isa_manual_cumulative_pnl_krw`). `tax_type`·`investment_horizon`은 `Portfolio`에도 같은 컬럼 — 목표 역산 추천이 (기간, 세제유형) 매칭에 사용
- `AssetSnapshot` — 일별 계좌 스냅샷. `(account_id, snapshot_date)` unique
- `Position` — 보유 포지션. `snapshot_id IS NULL` = 현재 포지션, NOT NULL = 스냅샷 시점
- `Transaction` — DEPOSIT/WITHDRAWAL/DIVIDEND/INTEREST. INTEREST는 금융소득 종합과세 판정 전용 — **입출금 흐름 집계는 DEPOSIT/WITHDRAWAL을 명시 필터**하는 관례 유지. `amount_usd`는 달러로 들어온 거래의 원래 금액(표시용) — 합계·수익률은 원화 `amount`만. `source=BROKER`는 증권사 거래내역에서 자동으로 가져온 행(계좌별 연동 시작일 이후, `constants.TX_IMPORT_DATA_SOURCES`만) — 한 번 본 증권사 거래는 장부 `BrokerTransactionImport`가 기억해 사용자가 지운 행도 다시 들어오지 않는다(지우는 경로는 `forget_deleted_transaction`을 거칠 것)
- `TradeRecord` — 직접 적거나 추정을 확정한 매수/매도(`price_krw`, 달러로 적은 해외는 `price_usd`도 — 표시·수정용, 계산은 원화만. 확정한 기록만 `estimated_on`·`estimated_qty`). 기간별 매수 수익률 + KIS 실전 외 계좌의 해외 양도세 실현손익에 사용. `Transaction`과 **의도적으로 분리**(섞으면 유형 필터 없는 입출금 집계 오염). Position을 자동 수정하지 않음. 브로커 sync는 체결(매매)내역을 가져오지 않음
- `InvestmentChallenge` — DEPOSIT/RETURN_PCT/TARGET_VALUE. `account_id`는 DEPOSIT만. 진행률·스트릭은 저장 안 하고 매 조회 재계산
- `UserSettings` — 브로커 자격증명(AES-256), 투자·입금 목표, 추천 옵션, 알림 옵트인. `PUT /settings/goal`은 **보낸 키만** 바꾼다(`model_fields_set` — 명시적 null은 비우고 생략은 유지). `challenge_reminders_enabled`는 챌린지별 알림 ON으로 첫 챌린지 생성 시 자동 True(이중 게이트 방지)

### 디렉터리별 문서

아래 목록·함정은 해당 디렉터리의 `CLAUDE.md`에 있다. 그 디렉터리 파일을 Read로 열 때 자동 로드되므로, **`cat`·`grep`으로만 봤거나 새 파일을 만들 땐 먼저 직접 읽는다.** 파일 추가·삭제 시 그 문서의 목록을 갱신한다.

| 문서 | 내용 |
|---|---|
| `app/api/CLAUDE.md` | 라우터 목록 |
| `app/services/CLAUDE.md` | 서비스 관례·목록 (`rebalancing/`·`goal/`은 각자 문서) |
| `app/services/rebalancing/CLAUDE.md` | 분석·AUTO 플랜·주문 실행·취소 |
| `app/services/goal/CLAUDE.md` | 목표 역산 추천 |
| `app/jobs/CLAUDE.md` | 잡 주기표·새 잡 절차·스케줄러 실행 제약(서버 슬립·중복 실행) |

그 디렉터리 밖에서 작업해도 지킬 것:

- 리밸런싱 **그룹 행은 수량이 없다**(`shares_to_trade=None`) — 수량을 쓰면 `expand_group_items`/`iter_trade_items`로 펼친다.
- 추천 캐시 무효화는 `invalidate_goal_recommendation_caches`로만, 세금 입력이 바뀌는 새 경로는 `invalidate_tax_action_items_cache`도 부른다.
- **브로커 토큰 발급은 DB commit을 한다** — `FOR UPDATE` 락이 풀리므로 잠그기 전에 받고, 잠근 뒤 재확인한다. 이미 읽은 행을 다시 잠글 땐 `populate_existing=True`.
- 하루 1회 잡은 서버가 깨어 있는 평일 07:20~다음 날 01:00 KST 안에 둔다. Actions 백업과 겹치는 알림은 발송 전 `claim_durable`로 선점한다.
- 서비스에서 API 계층을 import하지 않는다.

### 그 외 패키지

```
schemas/        Pydantic(라우터 인라인 스키마 금지 — 알림은 schemas/alert.py). rebalancing/ 패키지는 __init__.py 재노출(from app.schemas.rebalancing import X 유지). service_dtypes.py는 서비스 내부 TypedDict, _validators.py는 공용 금액 검증(NaN·Infinity 거부)·KST 미래 날짜 거부(`NotFutureDate`)
core/
  config.py     Settings(pydantic-settings)
  database.py   async engine/session. `release_read_connection(db)` — 외부 I/O 직전에 읽기 트랜잭션을 끝내 커넥션 반납(풀 5+2 고갈 방지). 읽기 경로에서만
  request_metrics.py 요청 단위 DB 쿼리 수·시간(ContextVar). 잡에선 no-op
  sentry_options.py `data_collection` — 쿼리스트링은 끈다(KIS `CANO` 계좌번호가 기본 denylist에 안 걸림). 경로의 이메일 링크 토큰은 `scrub_event`(before_send)·`scrub_span`(before_send_span — 3.0은 트랜잭션 대신 span) + 요청 로그 `redact_url_path`(경로·`token=` 쿼리 — 메일 링크 페이지가 Referer로 실린다, 헤더 span 속성은 리스트). 3.0엔 `before_send_transaction`이 없다. **토큰 경로가 찍히는 로그는 전부 `redact_url_path`로** — uvicorn 접속 로그는 structlog를 안 거쳐 이미지에서 끈다(`--no-access-log`). 프론트는 `Referrer-Policy: strict-origin`으로 토큰이 Referer에 실리는 것 자체를 막는다 — 마스킹은 이중 방어
  timing.py     `StepTimer` — 단계 계측은 이것만. 로그 요약은 `scripts/summarize_timing_logs.py`
  job_runner.py report_job_failure · report_handled_failure(스택 없는 capture — 자격증명 지역변수 보호) · run_per_user. **`except`+`logger.error`만으로는 Sentry에 안 간다**(structlog는 stdlib logging 미경유)
  logging.py    structlog 시크릿 redact. **응답·DB·알림에 예외 사유는 str(e) 대신 public_error_message(e)**(계좌번호 유출 방지). 마스킹은 utils/masking.py
  cache_store.py in-memory TTL 캐시. `__bool__`은 항상 참(빈 store가 falsy면 `if cache:`가 쓰기를 건너뜀). **프로세스 로컬** — 인스턴스 2개↑면 무효화 미전파(단일 전제)
kis/            **달러 예수금은 체결기준현재잔고(`CTRP6504R`) `output2`의 USD 행**(외화가 없으면 빈 목록 → 0) — 해외잔고(`TTTS3012R`) `output2`엔 매입·손익 합계뿐(외화예수금 칸 없음). **해외 거래소 코드 체계가 둘**: 주문/잔고 NASD/NYSE/AMEX vs 시세 NAS/NYS/AMS. **잔고의 NASD는 실전=미국 전체, 모의=나스닥** — ticker로 중복 제거.
                NYSE Arca ETF(SPY·VOO 등)를 AMEX로 분류 → `exchange_master.resolve_kis_overseas_market()`로 주문·시세 직전 보정(키움은 무보정)
                `rights.py` 국내 배당(권리현황 `CTRGA011R`)은 **기간이 권리 기준일 기준** — 지급일로 거르려면 앞을 150일 더 읽는다. 입출금·해외 배당 계좌 조회 TR은 없다
kiwoom/         rate limit 4/s, return_code=5 = rate limit. `history.py` 거래내역(kt00015·ust21100 `tp=1`)은 유형을 적요 `rmrk_nm`, 방향을 `io_tp`로 가른다 — 거래종류명 "입출금"엔 "출금"이 들어 있어 쓰면 입금이 출금이 된다. 미국 금액은 `fc_*` 칸(원화 칸 0). 환전(`forex.py`)은 kt00015 `tp=F` — 1년 이내씩, 연달아 부르면 429라 1초 간격. 문구 확인은 `scripts/probe_broker_transactions.py`. 실계좌 확인 목록(remaining-tasks P1)의 조회·매매 전후 판정은 `scripts/probe_account_checks.py`
toss/           **IP 관리에 서버 IP 등록 필수**(미등록 403 edge-blocked). 샌드박스 없음, rate 1/s
meritz/         **오류가 전부 HTTP 500 + 본문 `rsp_cd`**(입력 오류·rate limit `EGW00200`·토큰 만료까지) — `broker_request(raise_error_body=)`로 본문 코드 판정.
                성공 코드는 API마다 다름(0000/5766/0001) — 200이면 성공. `mac_address` 헤더 필수(값 검증 없음, 고정 더미). 샌드박스 없음.
                통합 보유종목은 해외 행(J)이 섞여 버리고 해외는 전용 API. AMEX(0066)에 Arca ETF가 섞여 `"US"`로 두고 Yahoo 보강
                거래내역(`history.py`): 세후 = 거래금액 − `if_fee_excl_amt`(이름과 달리 원천징수 합계, 행 통화). `cnft_acnm`에 은행 계좌번호·이름이 있어 읽지 않는다. 이자·RP 행이 많아 7일씩 나눠 부른다
                환전 내역(`forex.py`)은 한 페이지 30건이라 상한이 따로다(오래된 내역은 `providers/_fx_history`가 저장해 이어 읽는다). 앱의 "1달러 환율"(`vltn_exrt`)은 평균이 아니라 **현재 평가환율** — 평균은 환전 내역으로만 낼 수 있다
                주문(`order.py`): **`warn_cls_code`≠0이면 `rsp_cd=0001`이어도 미접수**(자동 재전송 금지), 접수 여부 불명은 기본값 — 확정 거부로 아는 코드(`MERITZ_ORDER_REJECTED_CODE`)만 거부로 본다. 해외 취소는 주문내역에서 일자(**미국 현지일**)·잔량 조회
providers/
  http_client.py broker_request(retry_on_request_error=False)는 주문·취소 접수 전용 — 응답 유실 시 중복 주문 방지(5xx도 재시도 안 함).
                잔고 연속조회 **상한 도달·연속키 반복 시 부분 목록 대신 raise**(부분 결과는 나머지 보유를 "매도됨"으로 만듦)
  base.py · kis_/kiwoom_/toss_/meritz_/manual_provider.py · _token_cache · _retry · _fx_history · _overseas_cache · _error_mapping
  _overseas_name_enrichment.py  시장 미확정 시 **같은 사용자 현재 보유에 저장된 시장 → NASDAQ** 폴백(`db`·`user_id`를 넘겨야 저장값을 본다 — 메모리 캐시는 재시작에 사라진다) — 키움 주문 오라우팅 위험이라 1h만 캐시
utils/
  cache_keys.py · cache_invalidation.py  SCAN 패턴이 cache_keys 빌더 포맷과 맞아야 함(드리프트 테스트가 검사)
  durable_state.py    재시작에도 유지할 상태(Postgres). 다중 프로세스 선점은 claim_durable()(get→set은 경합)
  circuit_breaker.py  재시작 시 초기화
  kst.py              "오늘 보냈나" 비교는 kst_day_start
  pykrx_util.py       **pykrx 호출은 반드시 `with quiet_pykrx() as stock:` 안에서** — 동시 호출 시 프로세스 크래시
  naver_retry.py      Naver 모바일 API는 `naver_get_json` + `except NAVER_FAILURES`
  quota_lock.py       사용자당 생성 상한 — users 행 `FOR NO KEY UPDATE`(`FOR UPDATE`는 FK INSERT와 교착). 새 상한도 이것으로
  market_hours.py     KRX·NYSE 휴장일. **수능일은 `_KRX_CSAT_DAYS`에 해마다 추가**
  currency · masking · inproc_lock(단일 프로세스 전제) · metrics · pnl · numbers
limiter.py      키는 rate_limit_key(JWT sub / X-Forwarded-For 첫 hop — Vercel 프록시라 client.host는 공용).
                **인증 없이 상태를 바꾸거나 토큰을 받는 라우트는 ip_rate_limit_key + peer_rate_limit_key 두 데코레이터를 겹친다**(테스트가 검사)
enums.py        도메인 StrEnum — 매직 스트링 대신
constants.py    시장·자산유형 집합, ORDER_EXECUTABLE_ASSET_TYPES(토스 제외, 수동 주문·취소), AUTO_EXECUTABLE_ASSET_TYPES(자동 실행 — 새 브로커는 실계좌 검증 뒤), is_non_tradable(), uses_mock_trading()(모의 계좌 판정 — `is_mock_mode` 컬럼 기본값이 True라 컬럼만 보지 말 것), ORDER_ROUTABLE_MARKETS(주문 가능 시장 — 실행기는 NYSE·NASDAQ·AMEX 밖 해외를 KRX 주문으로 내므로 그 밖은 SKIPPED). **새 브로커는 여기에만 추가**(서비스별 로컬 집합 금지)
exceptions.py   AppError 계열(전역 핸들러가 변환) + SyncError 계열
scheduler.py    init_scheduler()의 jobs 스펙 리스트
```

### 횡단 관심사

- **현재가**: `market_data/price_service.fetch_prices_batch` 한 경로만(캐시 15분 → 국내 Naver→pykrx → Yahoo → KIS). 새 시세 조회를 따로 만들지 말 것. 전일 대비 등락률은 `market_data/daily_change.fetch_daily_changes` 한 경로(현재가 캐시는 가격만 담는다).
- **USD/KRW**: `utils/currency.get_usd_krw_rate(cache)` → 캐시 없으면 `settings.usd_krw_fallback_rate`. KIS 성공 시 `cache_usd_krw_rate()`. 테스트 patch 경로 `app.utils.currency.cache_usd_krw_rate`.
  - **함정**: 새로 조회한 값만 캐시한다(`refresh_usd_krw`) — fallback을 `cache_usd_krw_rate`에 넣으면 모든 경로가 실환율로 믿는다. 스냅샷·거래 행 같은 영구 기록은 `require_live_usd_krw`(없으면 503), 브로커 동기화는 `sync_usd_krw_rate`(달러 자산이 있으면 실패 처리).
  - **함정**: fallback(1300)은 평가액 환산용. 환율로 알림 발동·위치 판정을 하면 `fetch_usd_krw(..., allow_fallback=False)`(없으면 0.0) 또는 `get_live_or_cached_usd_krw`의 실값 여부로 거를 것 — 고정값이 실환율로 쓰이면 BELOW 알림 거짓 발동.
- **브로커 예수금**: `deposit_krw`는 **D+2 정산 후 예수금**(키움 `d2_entra`, KIS `prvs_rcdl_excc_amt`) — D+0을 쓰면 매도대금이 빠져 며칠간 총자산이 어긋남. 부재 시 D+0 폴백 + 경고 로그. FULL 매수 예산은 별도(키움 `orderable_krw`, KIS `get_orderable_cash()`). `deposit_usd`는 해외 조회 실패 시 `None`으로 기존 값 유지, 확정 `0.0`일 때만 갱신 — 달러 기준 시각은 `last_synced_at`이 아니라 확정될 때만 찍는 `deposit_usd_synced_at`.
- **인증**: 백엔드는 토큰을 발급하지 않는다. `api/deps.py` `get_current_user`가 Supabase JWKS로 검증만. nestlio도 같은 JWT로 `/external/*`.
- **미들웨어(`main.py`)**: slowapi, CORS, GZip, Request ID, 보안 헤더, 요청 로깅. `RequestValidationError`는 NaN/Infinity를 None으로 바꿔 422(기본 핸들러는 500). 그 외 예외는 `redact_secrets()` 후 500. 백엔드 CSP는 API 응답용 — 실제 프론트 CSP는 `frontend/vercel.json`.

---

## Absolute Rules

**자격증명**: KIS/키움/메리츠 App Key·Secret, 토스 Client ID·Secret은 `credential_service.encrypt()` 후 저장, 읽을 때 `decrypt()`. 평문 저장·로그 출력 금지.

**금액**: `Numeric(18, 2)` / `Mapped[float | None]`. 전부 KRW 저장(루트 Key Constraints).

**SQLAlchemy async**
```python
row = await db.scalar(select(Model).where(...))
rows = (await db.execute(select(Model).where(...))).scalars().all()
db.add(obj); await db.commit(); await db.refresh(obj)
```
- Boolean 필터는 `Model.is_active == True`(E712 제외라 noqa 불필요). 활성 계좌는 `_account_queries`의 stmt 헬퍼 우선.

**FK cascade**: `user_id` → `ondelete="CASCADE"`, `account_id` → `ondelete="SET NULL"`(내역 보존).

**로깅**: `structlog`, 이벤트명 snake_case + key=value — `logger.info("account_synced", account_id=str(account.id), positions=len(positions))`.

**날짜/시각 (KST)**
- 운영 서버는 UTC. 사용자 기준 "오늘"(스냅샷 날짜·연도·dedup)은 `date.today()`/`datetime.now()` 금지 → `app.utils.kst`의 `today_kst()`/`now_kst()`/`KST`.
- 예외: 미국 데이터 소스 기준이 필요한 곳(FRED `realtime_start` 등)은 `economic_indicator_service._fred_today()`(US Central).
- DB 타임스탬프(`created_at` 등)는 `datetime.now(UTC)`.

**알림 타입**: `alert_history.alert_type`은 `String(40)` — 새 타입 문자열은 40자 이하(`tests/test_alert_type_length.py`가 검사, 초과 시 조용히 저장 실패).

**HTTP 에러**: 사용자 노출 메시지는 한국어. 서비스는 `app.exceptions`의 `AppError` 하위(`BadRequestError`·`NotFoundError`·`ConflictError`·`UnprocessableError` 등)를 raise — `HTTPException`은 라우터·의존성에서만. 서비스에서 `except AppError: raise`로 다시 올려야 하는 곳(아래 `except Exception`이 502로 덮는 경로)을 놓치지 말 것.

**yfinance**: 동기 라이브러리 → `asyncio.get_running_loop().run_in_executor(None, fn)`. 동시성은 `yahoo_price._yfinance_sem` 재사용(새 세마포어 금지).

**Pydantic v2**: ORM 매핑 스키마는 `model_config = {"from_attributes": True}`. `Optional[X]` 대신 `X | None`.

**계좌 소유권**: account_id를 받는 라우터는 직접 조회 금지 → `get_owned_account`/`get_owned_or_404`(타 유저 계좌는 404로 통일).

**새 라우터/모델**: 라우터는 `api/v1/router.py`에 `include_router()`. 모델은 `app/models/__init__.py`에 import. E2E 순서: 모델 → 스키마 → 서비스 → 라우터 → router 등록 → models/__init__ import → 마이그레이션 → 테스트 → `app/api`·`app/services` 문서 목록 갱신.

**Rate Limiting**: `@limiter.limit("X/minute")`를 달면 시그니처에 `request: Request` 필수.
```python
@router.get("/endpoint")
@limiter.limit("60/minute")
async def my_endpoint(request: Request, ...):
```
