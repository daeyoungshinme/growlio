# 계획 167 — 기술부채 감사 (165·166·dev.sh 첫 감사)

## Context
마지막 감사(계획165) 이후 들어온 변경을 처음 점검했다. 대상은 165(#369), dev.sh 재기동(#370), 메리츠 연동(#371~#374)이다.
메리츠는 자동 실행까지 열려 실제 주문이 나가는 경로라 공식 명세와 `open-api-studio`(errors.md·corrections.md·client.py)를 코드와 대조했다.

**점검 결과**
- 정상: ruff·mypy 0건, TODO 0건, main CI 성공. 로컬 node_modules는 현재 브랜치(#375)의 lock과 일치.
- 테스트 전체 실행은 이번에 하지 않았다(계획 단계).
- Dependabot 경보는 tar(개발용, high) 3건이고 열려 있는 **#375**가 고친다. 검사는 모두 통과했다 → 사용자가 머지.
- 165의 다음 개장 기한 연기, `_tick_eligible` 일치, 자격증명 삭제·탈퇴 토큰 정리, 해외 취소(현지일·잔량)에서는 결함을 찾지 못했다.

## 배치 A — 메리츠 주문 경로

**A1. 해외 조회가 막히면 국내 주문·취소까지 막힌다 (중)**
- `execution_service.get_checked_meritz_token`이 토큰 확인에 해외 `orders/estimate`를 쓴다. 해외 권한이 없거나(`0760`) 해외 조회만 장애면 `MeritzApiError`가 나고, 국내 주문 그룹 전체가 FAILED, 국내 취소도 실패한다.
- 수정: 토큰 확인을 원화 예수금 조회로 바꾼다. `meritz/balance.py`에 `check_token(access_token)`(GET `MERITZ_DEPOSIT_PATH`)을 두고 `_check`가 부른다.
- 해외 매수 여력은 `meritz_ops`·`fetch_usd_buying_power`가 따로 조회하므로 그대로다.

**A2. 모르는 게이트웨이 오류를 확정 거부로 적는다 (중, 이중 주문 위험)**
- `meritz/order.py._submit`은 `EGW00002`만 "접수 여부 불명"이고 나머지는 전부 거부다. 공식 목록에 없는 `EGW*`(KIS는 같은 접두사 체계에 시간 초과 코드가 있다)나 손상된 `rsp_cd`가 오면, 접수됐을 수 있는 주문을 "실패"로 안내해 재주문을 유도한다. 실제 발생을 확인한 것은 아니고 안전한 쪽으로 기본값을 바꾸는 것이다.
- 수정: `meritz/constants.py`의 `MERITZ_ORDER_UNKNOWN_CODES`를 거부 허용 목록으로 뒤집는다.
  - 확정 거부: 숫자 업무 코드(4자리), `IGW*`(입력 검증), 문서화된 `EGW00103`·`EGW00202`. 토큰 오류와 `EGW00200`은 앞 단계에서 지금처럼 처리된다.
  - 그 밖(미지의 `EGW*`, 손상 코드)은 `OUTCOME_UNKNOWN_MARKER`가 든 `BrokerRequestError`.
- 취소도 `_submit`을 쓰므로 "취소 실패" 기록 대신 502 "증권사 앱에서 확인"이 된다(기존 규칙과 같음).

**A3. 연속조회 신호 이중 확인 (소, 예방)**
- 공식 클라이언트는 계좌 계열의 다음 페이지를 `rsp_cd == "5762"`로, 우리 `fetch_all_pages`는 `tr_cont == "1"`로 본다. 명세 예시는 둘이 함께 와서 지금은 맞다. 다만 한쪽이 빠지면 부분 목록이 저장돼 나머지 보유가 "매도됨"이 된다. 실측 계좌는 3종목이라 2페이지를 확인한 적이 없다.
- 수정: 둘 중 하나라도 있으면 이어서 조회하고, 키가 없으면 지금처럼 raise.

## 배치 B — 모의투자 표시 (실버그)
- `AssetAccount.is_mock_mode` 기본값이 True라 **수기 계좌 전부와 166 이전 토스 계좌**가 True로 저장돼 있다. `PortfolioAccountSelector.tsx`가 이 값만 보고 "(모의)"를 붙인다.
- 메리츠는 프론트 모달만 false로 보낸다. 서버에는 방어가 없어, API로 True가 저장되면 실주문이 이력에 "모의"로 남고 `hasRealAccount`(실계좌 확인 안내)도 빠진다.
- 수정: `constants.uses_mock_trading`(플래그 + KIS·키움) 하나로 통일 — 계좌 응답·생성, 실행 이력, 실시간 잔고 응답. 세금용 `is_paper_account`는 그 위에 `data_source` 조건을 얹는다.
  - `is_paper_account`를 실행 경로에 그대로 쓰지 않은 이유: `data_source` 조건 때문에 모의 키를 쓰는 계좌가 실계좌 주문으로 바뀔 수 있다.
- 기존 행은 응답에서 보정되므로 **마이그레이션은 없다**.

## 배치 C — 낡은 문구·암묵 분기
- `BrokerCredentialFields.tsx` 메리츠 안내 "지금은 잔고 조회만 됩니다"는 **사실과 다르다**(수동·자동 주문 모두 열림) → "조회와 주문(수동·자동 실행)을 지원하고 모의투자가 없어 모든 주문이 실제 주문입니다"로 바꾼다.
- `CredentialDisconnectButton.tsx` 메리츠: "자동 동기화·**자동 매매**가 중단됩니다".
- `api/v1/rebalancing.py` 400 문구 "KIS/키움/토스 계좌만"에 메리츠 추가. 같은 종류의 docstring(`_account_queries`, `asset_sync`, `broker_balance_service`)과 `frontend/src/utils/accounts.ts` 주석도 정리한다.
- `usd_buying_power.fetch_usd_buying_power`의 `else → KIS`를 `STOCK_KIS` 명시 분기로 바꾸고 그 외는 None. 166이 다른 곳에서 없앤 패턴이 여기만 남았다.

## 배치 D — 문서
- `docs/plans/167-technical-debt-2026-12-03.md` 신설, README 행 추가.
- `docs/remaining-tasks.md` P1에 메리츠 확인 2건 추가(현재 빠져 있다)
  - 해외 매도 직후 `estimate`의 주문가능 달러가 매도 대금을 이미 포함하는지 → 포함이면 `meritz_ops`의 `pending_sell_usd` 가산 제거.
  - 보유 30종목 초과 계좌가 생기면 연속조회 실동작.
- `backend/CLAUDE.md`: `meritz/` 줄의 접수 불명 규칙, `constants.py` 줄의 모의 판정 함수 갱신.

## 하지 않는 것 (감사 기록에 이유 남김)
- 메리츠 `pending_sell_usd` 제거: 실계좌 확인 전이라 166 결정을 유지한다.
- dev.sh `npm ls --depth=0`은 전이 의존성만 바뀐 lock을 못 잡는다. 서버가 죽는 직접 의존성 불일치는 잡고, 전체 검사는 느리고 불필요한 재설치 위험이 있다.
- 메리츠 `orderable_krw or deposit_krw` 폴백: 키움과 같은 기존 규칙이고 과대면 증권사가 거부한다.
- 해외 실현손익 자동 집계·통합증거금: 166 범위 밖 그대로.

## 테스트
- `test_meritz_order.py`: 미지 `EGW*`·손상 코드 → 불명, `IGW*`·숫자 코드·`0760` → 거부, 취소도 동일.
- `test_meritz_order_executor.py`: 해외 estimate가 `0760`이어도 국내 주문이 나간다. 토큰 만료 시 예수금 조회로 재발급한다(기존 테스트 patch 대상 변경).
- `test_meritz_balance.py`: `5762`만 온 경우 이어 조회, `5762`+키 없음 → raise.
- `test_assets_api_extended.py`: 수기·토스·메리츠 True 행 → 응답 False, KIS·키움 모의는 True 유지, 메리츠를 True로 생성해도 False 저장.
- 실행 이력: 메리츠 `is_mock_mode=True` 행도 `is_mock=False`로 기록.
- `usd_buying_power`: 모르는 유형은 None. 프론트: 메리츠 안내 문구.

## 검증
```bash
cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy app/ && uv run pytest --cov=app
cd frontend && npm run lint -- --max-warnings 0 && npm run format:check && npm run typecheck && npm run test
```
- 프론트 테스트는 대문자 경로 `D:\project\growlio\frontend`에서 실행. 모델 변경이 없어 `alembic check`는 필요 없다.
- 화면: 계좌 추가 › 메리츠 안내 문구, 포트폴리오 편집기의 수기 계좌에 "(모의)"가 없는지 확인.
- 실계좌 주문 시험은 하지 않는다.

## 진행 순서
1. 사용자가 #375 머지.
2. main에서 `fix/167-tech-debt` 브랜치 → A·B·C·D를 배치별 커밋 → PR 1개. 규모가 작아 나누지 않는다. 마이그레이션이 없어 운영 수동 작업도 없다.
