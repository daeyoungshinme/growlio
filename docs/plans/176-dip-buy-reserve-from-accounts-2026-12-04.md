# 계획176 — 낙폭 추매 여윳돈을 실제 계좌 잔액에서 가져오기

## Context

계획 › 적립 계획 "낙폭 추매 안내"의 여윳돈은 지금 `DipBuySettings.reserve_krw`에 **수기로 넣은 숫자**다. "추매했어요"를 누르면 거기서 차감되고, 입금·이자·다른 매매로 실제 현금이 바뀌어도 반영되지 않아 실제 계좌와 금방 어긋난다. 사용자가 고른 계좌(증권 예수금·은행/CMA 잔액)를 여윳돈의 출처로 삼아 **계좌 잔액에서 계산**하도록 한다.

사용자 결정(2026-12-04):
- 여러 계좌를 골라 합산한다
- 합계에서 **"남겨둘 금액"**(적립 자동매수용 등)을 뺀 나머지를 여윳돈으로 본다
- **직접 입력 방식도 유지**한다 — "직접 입력 / 계좌에서 가져오기" 선택, 기존 사용자는 직접 입력 그대로
- 증권 계좌 **달러 예수금도 원화로 환산해 포함**한다

원칙(기존 유지): 주문 없음, 포트폴리오와 무관, **조회 경로에서 증권사 실시간 조회 금지**(plans/127과 같은 이유 — 저장된 동기화 값만 읽는다. Actions 백업 잡도 자격증명 없이 돈다).

## 설계

### 여윳돈 계산 (ACCOUNTS 모드)

```
여윳돈 = max(0, Σ 계좌 현금 − 남겨둘 금액 − 아직 잔액에 안 빠진 추매액)
```

- **계좌 현금**
  - 증권 계좌(`POSITION_STOCK_ASSET_TYPES`): `deposit_krw` + `deposit_usd`×환율. 달러는 추가 환전 항목이 그 계좌에 둔 달러(`fx_plan_service.reserved_usd_by_account`)를 빼고 넣는다(여행 달러가 추매 여윳돈으로 잡히지 않게)
  - 은행·예금(`CASH_EQUIVALENT_ACCOUNT_TYPES`): 최신 스냅샷 `amount_krw`(`_snapshot_queries.latest_snapshot_rows`) — 리밸런싱 `_cash_equivalent_total`과 같은 값
  - 그 외 유형(부동산·기타)은 고를 수 없다. 비활성(삭제) 계좌는 읽을 때 걸러 낸다(소프트 삭제라 FK가 안 걸림 — JSONB id 목록이라 정리 불필요)
- **환율**: `get_live_or_cached_usd_krw(cache)` — 실환율이 아니면 fallback으로 환산하되 응답에 `usd_rate_is_live=false`를 실어 화면에 "환율 추정" 표시(금액 크기만 정하고 알림 발동 판정이 아니므로 fallback 허용)
- **잔액 기준 시각**(계좌별 `as_of`): 브로커 계좌는 `last_synced_at`(달러는 `deposit_usd_synced_at`과 더 늦은 쪽 아님 — 원화 기준 `last_synced_at`), 수기 증권 계좌·은행 계좌는 `manual_updated_at`(없으면 최신 스냅샷 `created_at`)
- **이중 차감 방지(핵심 함정)**: 추매 후 잔액은 다음 동기화/수기 수정 때에야 줄어든다. 그 사이 `pool = 여윳돈 + 사이클 추매액`이 부풀지 않도록, 완료 기록 중 **`done_at`이 그 계좌 `as_of`보다 늦은 것**만 "아직 안 빠진 추매액"으로 뺀다
  - 이를 위해 완료 기록(`DipBuyRule.completed` 항목)에 `account_id`를 남긴다("추매했어요" 모달에서 산 계좌 선택, 계좌가 하나면 자동). `account_id` 없는 옛 기록/직접 입력 모드 기록은 선택 계좌 중 가장 늦은 `as_of`와 비교
  - 사이클 초기화(회복)로 `completed`가 비면 자연히 사라진다
- `deposit_krw`가 D+2 정산 예수금이라 매수 직후 동기화하면 바로 줄어든다(브로커 계좌는 빠르게 정합)

### 모드별 동작

| | MANUAL(기존) | ACCOUNTS(신규) |
|---|---|---|
| 여윳돈 | `reserve_krw` 저장값 | 위 계산식(저장 안 함) |
| "추매했어요" | `reserve_krw`에서 차감 | 차감 안 함 — 완료 기록(+`account_id`)만 |
| 설정 저장 시 사이클 기준액 재계산(`_rebase_cycles`) | 금액이 바뀌면 | 모드·계좌·남겨둘 금액이 바뀌면(계산된 여윳돈으로) |

모드 전환 시 `reserve_krw`는 그대로 둔다(다시 직접 입력으로 돌아오면 옛 값이 보이게 — 화면에서 전환 시 현재 계산값을 채워 줄지 선택 가능하게 프리필).

## 변경 내용

### 백엔드

1. **모델·마이그레이션** — `app/models/dip_buy.py` `DipBuySettings`에 추가
   - `reserve_source: String(8)` NOT NULL default/server_default `"MANUAL"` (`MANUAL`|`ACCOUNTS`)
   - `reserve_account_ids: JSONB` NOT NULL server_default `'[]'` (계좌 UUID 문자열 목록)
   - `reserve_keep_krw: Numeric(18,2)` NOT NULL server_default `0`
   - 마이그레이션 `alembic/versions/db3_dip_buy_reserve_accounts.py`(down_revision = 현재 head — `alembic heads`로 확인). **운영 공유 Supabase에 수동 적용** 필요(코드 배포 전)
2. **신규 순수/조회 모듈** `app/services/dip_buy_reserve.py`
   - `@dataclass ReserveAccount(account_id, name, asset_type, cash_krw, deposit_usd, as_of, source)` / `ReserveResolution(reserve_krw, accounts, keep_krw, pending_spent_krw, usd_rate_is_live, missing_account_ids)`
   - `pending_spent(rules_completed, as_of_by_account, fallback_as_of)` — 순수(테스트 쉬움)
   - `async resolve_reserve(db, cache, user_id, settings, rules) -> ReserveResolution` — MANUAL이면 `reserve_krw` 그대로, ACCOUNTS면 위 계산. **증권사 호출 없음**
   - `ELIGIBLE_RESERVE_ASSET_TYPES = POSITION_STOCK_ASSET_TYPES | CASH_EQUIVALENT_ACCOUNT_TYPES` (`app/constants.py`에 두지 말고 여기 — 이 기능 전용)
3. **`app/services/dip_buy_service.py`**
   - `summarize_rules(settings, rules, drawdowns)` → `summarize_rules(reserve_krw, paused, rules, drawdowns)`로 바꿔 여윳돈을 인자로 받는다(순수 유지)
   - `UserDipBuySummary`에 `reserve: ReserveResolution` 필드, `reserve_krw` 프로퍼티는 거기서
   - `summarize_user`: `resolve_reserve` 호출 후 `summarize_rules`
   - `_shrink_others`·`update_rule`의 `reserve_pool(settings.reserve_krw …)` 3곳 → 계산된 여윳돈 사용(공용 헬퍼 `_current_reserve(db, cache, user_id, settings, rules)`)
   - `upsert_settings(..., reserve_source, reserve_account_ids, reserve_keep_krw)`: ACCOUNTS면 계좌 소유·활성·허용 유형 검증(타 사용자/불가 유형은 400, 최소 1개, 최대 20개), 바뀐 경우 계산 여윳돈으로 `_rebase_cycles`
   - `mark_completed(..., account_id)`: 시세·여윳돈 계산은 **잠그기 전에**(기존 규칙: 락 쥔 채 외부 I/O 금지), ACCOUNTS면 `reserve_krw` 차감 생략·`account_id`(선택 계좌 중 하나여야 함, 하나뿐이면 자동) 기록. MANUAL은 기존 그대로
4. **스키마** `app/schemas/dip_buy.py`
   - `DipBuySettingsUpsert`: `reserve_source: Literal["MANUAL","ACCOUNTS"] = "MANUAL"`, `reserve_account_ids: list[uuid.UUID] = []`, `reserve_keep_krw: NonNegativeAmount = 0`. `reserve_krw`는 MANUAL에서만 필수(model_validator)
   - `DipBuySettingsOut`: 위 3필드 + `reserve_accounts: list[DipBuyReserveAccountOut]`(이름·유형·현금·달러·기준 시각) + `pending_spent_krw` + `usd_rate_is_live`. `reserve_krw`는 **계산된 값**(기존 필드 의미 유지 → 카드·메일은 그대로 동작)
   - 완료 요청 바디에 `account_id: uuid.UUID | None`
5. **라우터** `app/api/v1/invest.py` — `GET /invest/dip-buy`, `PUT /dip-buy/settings`, 완료 엔드포인트가 새 필드 전달
6. **잡·메일** — `jobs/dca_dip_buy_notice.py`는 `summarize_user`를 그대로 쓰므로 자동 반영. 메일 "남은 여윳돈" 줄에 ACCOUNTS면 "(계좌 잔액 기준)" 표기(`email_templates/rebalancing_blocked.py`). Actions 백업 러너에서 `get_live_or_cached_usd_krw`가 실패해도 fallback으로 계속 가는지 확인
7. **문서** — `app/services/CLAUDE.md` dip_buy 줄에 "ACCOUNTS 모드는 저장 잔액만 읽는다(실시간 조회 금지)·`as_of` 뒤 완료 기록만 차감" 한 줄, 새 모듈 목록 추가

### 프론트엔드

1. **`api/dipBuy.ts`·`schemas/dipBuy.ts`** — 타입·zod에 새 필드(`reserve_source`·`reserve_account_ids`·`reserve_keep_krw`·`reserve_accounts`·`pending_spent_krw`·`usd_rate_is_live`), 완료 API에 `account_id`
2. **`components/invest/DipBuySettingsModal.tsx`**
   - 맨 위 `SegmentedControl` "직접 입력 / 계좌에서 가져오기"
   - 계좌 모드: `accountsQuery`(`api/queryOptions.ts`)로 허용 유형 계좌 체크박스 목록(계좌별 현금 표시 — 원화 + 달러는 `fmtUsd`), "남겨둘 금액 (원)" 입력(`fmtKrwPreview`), 하단에 "여윳돈 예상 = 합계 − 남겨둘 금액" 미리보기. 체크박스 그룹은 `<p id>` + `role="group" aria-labelledby`(a11y 테스트 규칙)
   - 허용 유형 판정은 `utils/accounts.ts`에 `isDipBuyReserveAccount(assetType)` 추가(백엔드 `ELIGIBLE_RESERVE_ASSET_TYPES`와 같은 규칙 — 표에 추가)
3. **`components/invest/DipBuyCard.tsx`**
   - 요약 줄: "남은 여윳돈 X · 계좌 N개 기준" + `InfoTip`으로 계좌별 금액·기준 시각(`relativeTime`)·남겨둘 금액·"반영 전 추매 −Y"·환율 추정 여부
   - 기준 시각이 오래된(예: 3일↑) 계좌가 있으면 "잔액이 오래됐어요 — 자산 › 계좌관리에서 동기화" 안내(`tabUrl` 빌더 사용), 선택 계좌가 삭제돼 0개면 설정 유도
   - "추매했어요" 모달: ACCOUNTS이고 계좌가 2개 이상이면 "산 계좌" select(`SELECT_SM`, `htmlFor`) — 기본 첫 증권 계좌. 성공 토스트 문구를 모드별로("다음 동기화 때 계좌 잔액에 반영돼요")
   - `poolKrw`는 서버 `reserve_krw`(계산값) + 사이클 추매액 그대로 → 규칙 모달 미리보기 변경 불필요
4. **`utils/queryInvalidation.ts`** — `HOLDINGS_QUERY_KEYS`에 `QUERY_KEYS.dipBuy` 추가(계좌 sync·CUD·수기 잔액 수정 시 여윳돈이 바뀜)
5. **`constants/queryConfig.ts`** — `dipBuy`가 persist 대상이면 응답 형태 변경이므로 `PERSIST_CACHE_BUSTER` 날짜 올림(필드 추가만이면 호환 — 확인 후 결정)
6. 문서: `frontend/src/components/CLAUDE.md` DipBuyCard 줄, `frontend/CLAUDE.md` 백엔드 공용 규칙 표에 `isDipBuyReserveAccount` ↔ `ELIGIBLE_RESERVE_ASSET_TYPES`

### 계획서

`docs/plans/176-dip-buy-reserve-from-accounts-2026-12-04.md`(이 내용 자기완결 정리) + `docs/plans/README.md` 인덱스 행.

## 재사용

- `services/accounts/_snapshot_queries.latest_snapshot_rows` — 은행 계좌 최신 잔액
- `services/accounts/_account_queries.active_accounts_stmt` — 활성 계좌
- `services/fx_plan_service.reserved_usd_by_account` — 여행용 달러 제외
- `utils/currency.get_live_or_cached_usd_krw` — 환율(+실값 여부)
- `dip_buy_calculator.reserve_pool`·`cycle_spent` — 그대로
- 프론트 `accountsQuery`, `SegmentedControl`, `InfoTip`, `fmtKrw`/`fmtUsd`/`relativeTime`, `utils/tabUrl`

## 테스트

- `backend/tests/test_dip_buy.py`(또는 신규 `test_dip_buy_reserve.py`)
  - `pending_spent`: as_of 이전/이후 완료, account_id 없는 기록 → 가장 늦은 as_of 비교, 사이클 리셋 후 0
  - `resolve_reserve`: 증권(원화+달러, 여행 달러 차감)·은행 합산 − 남겨둘 금액, 0 하한, 비활성 계좌 제외, 환율 fallback 시 `usd_rate_is_live=False`, MANUAL은 저장값
  - `upsert_settings`: 타 사용자 계좌·부동산 계좌 400, 빈 목록 400, MANUAL에서 `reserve_krw` 누락 422
  - `mark_completed`: ACCOUNTS는 `reserve_krw` 불변·`account_id` 기록, 선택 밖 계좌 400, MANUAL 기존 동작 회귀
  - 라우트: `GET /invest/dip-buy` 새 필드 직렬화
  - `test_real_db_upserts.py`: 새 컬럼 server_default 확인(JSONB `'[]'`)
- 프론트 `src/__tests__/components.dipBuyCard.test.tsx` — 계좌 모드 요약·오래된 잔액 안내·산 계좌 select, 설정 모달 모드 전환·미리보기; `utils/__tests__`에 `isDipBuyReserveAccount`

## 검증

```bash
cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy app/ && uv run pytest tests/test_dip_buy.py -x && uv run pytest
cd backend && uv run alembic check   # 로컬 DB(docker compose up -d db) 필요
cd D:\project\growlio\frontend && npm run lint -- --max-warnings 0 && npm run format:check && npm run typecheck && npm run test
```

수동: `bash dev.sh` → 계획 › 적립 계획 › 낙폭 추매 설정에서 "계좌에서 가져오기" 선택 → 증권 1·은행 1 계좌 체크, 남겨둘 금액 입력 → 카드 여윳돈 = 합계 − 남겨둘 금액 확인 → 추매 구간이 있으면 "추매했어요"(산 계좌 선택) → 여윳돈이 기록액만큼 줄어든 것 확인 → 그 계좌 동기화(또는 수기 잔액 수정) 후 이중으로 줄지 않는지 확인.

## 배포 주의

- 마이그레이션 `db3`는 **코드 배포 전** 공유 Supabase에 수동 적용(`bootstrap_alembic.py` → `alembic upgrade head`)
- 기존 사용자는 `reserve_source=MANUAL` 기본값이라 동작 변화 없음

## 구현 결과 (2026-12-04)

- 브랜치 `feat/176-dip-buy-reserve-accounts`. 계획대로 구현, 바뀐 점만:
  - `summarize_rules`는 시그니처를 바꾸지 않고 `reserve_krw=` 키워드로 계산값을 받는다(기존 호출·테스트 유지)
  - `mark_completed`는 계좌 현금(환율 포함)을 **잠그기 전에** 읽으려고 설정을 한 번 더(잠금 없이) 조회한다. 산 계좌를 안 보냈고 고른 계좌가 여럿이면 `account_id` 없이 기록 → 고른 계좌 중 가장 늦은 기준 시각과 비교
  - 응답 `settings`에 `manual_reserve_krw`(직접 입력 저장값)·`missing_account_count`(삭제된 계좌 수) 추가
  - 직접 입력으로 돌아가도 고른 계좌·남겨둘 금액은 지우지 않는다(다시 계좌 모드로 오면 그대로)
  - `dipBuy`는 persist 대상이 아니라 `PERSIST_CACHE_BUSTER`는 그대로
- 검증: 백엔드 ruff·mypy·pytest 4655 통과(커버리지 94%), 프론트 lint·format·typecheck·vitest 2455 통과. `alembic check`는 로컬 `.env`가 운영 공유 Supabase라 돌리지 않았고 `alembic upgrade --sql`로 DDL만 확인
- **남은 일**: 운영 공유 Supabase에 `db3` 적용(코드 배포 전), 실제 계좌로 화면 확인
