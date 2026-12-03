# 계획 171 — 기술부채 점검 (170 머지 후 첫 감사)

## Context
170(#380·#381)과 Dependabot #382~#385가 main에 머지된 직후 상태를 점검했다. 고칠 코드 결함은 **소규모 1건**이고, 나머지는 같은 종류의 재발 방지와 문서 갱신이다. 큰 부채는 찾지 못했으므로 작은 PR 하나로 끝낸다.

**확인한 것**
- 170 변경분 전체, 169 백엔드 커밋 중 A·C, 잡 시각과 서버 시간대: 회귀를 찾지 못했다.
- Dependabot 경보 조회 결과 0건, npm audit 0건, 열린 PR 0건, TODO 주석 없음.
- #384까지 main CI 성공. #385 CI는 다음 머지에 밀려 취소됐고, 최신 #383 CI는 조사 시점에 대기 중이었다(두 변경을 함께 검증하는 실행).
- 로컬 테스트·mypy는 돌리지 않았다(계획 단계). 프론트는 170 변경분·억제 주석·파일 크기·의존성만 봤다.

## 배치 A — 정규식에 실제 백스페이스 문자가 들어 있음 (소, 실버그)
- **위치**: `backend/app/services/tax/isa_service.py:44` `_DERIVATIVE_ETF_RE`. `\bX2\b`로 보이는 자리에 `\b` 두 글자가 아니라 0x08 문자가 저장돼 있다(146 B, af236781부터). 편집기에서는 `X2`로 보여 리뷰에서 드러나지 않았다.
- **영향**: 이름에 단독 `X2`만 있는 국내상장 ETF는 파생형으로 잡히지 않아 일반계좌 매매차익이 비과세로 계산된다. `레버리지|인버스|선물|2X`는 정상이라 실제로 걸리는 종목은 드물다.
- **수정**: 0x08 두 개를 `\b`로 바꾼다. 수정 뒤 바이트로 확인한다(`grep -nP '\x08'` 결과 0건).
- **테스트**: `tests/test_isa_service.py` `TestDerivativeDomesticEtfTaxable`의 기존 parametrize에 `"KODEX 200 X2"`(가상 이름)를 추가한다. 수정 전 코드에서 실패하는 것을 먼저 확인한다.

## 배치 B — 같은 오류의 재발 방지 (소)
- `backend/pyproject.toml` ruff `select`에 `PLE`(pylint 오류 규칙)를 추가한다. 현재 백엔드 전체(`alembic`·`tests` 포함) 위반은 위 2건뿐이라 추가 수정이 없다. pre-commit과 CI가 같은 설정을 쓴다.
- `backend/CLAUDE.md` Commands의 ruff 규칙 목록에 `PLE`를 더한다.
- `PERF`·`TRY400`·`ARG`는 켜지 않는다. `TRY400` 일부는 자격증명이 스택에 실리지 않게 일부러 `logger.error`를 쓴 곳이고, `ARG` 194건은 대부분 라우트의 `request` 인자로 보인다(전수 확인은 안 함).

## 배치 C — 문서
- `docs/plans/171-technical-debt-2026-12-03c.md` 신설(이 계획과 결과), `docs/plans/README.md`에 171 행 추가, 170 행 상태를 "머지(#380·#381)"로 바꾼다.
- `docs/remaining-tasks.md` 완료 줄: 170을 머지로, 171 추가.
- 메모리: 170 상태를 머지로 갱신하고 171 기록과 인덱스 한 줄을 추가한다.

## 하지 않는 것
- Capacitor 9, React 19, TypeScript 7: 기존 보류 유지(P3-C, 109).
- 남은 minor·patch(axios 1.22, sentry 11.23 등): 주간 Dependabot에 맡긴다.
- 500~600줄 파일 분할: 130에서 분할·보류를 정했고 새로 나눌 이유를 찾지 못했다.
- Actions 백업 3시간 간격과 07:50 동기화: 새 설정의 실행 기록이 쌓인 뒤 판단한다(P2).
- 실계좌·실기기 확인(P1), 사용자 결정(P4).

## 진행 순서
1. 원격 main을 받아(#382~#385 포함) `fix/171-tech-debt` 브랜치를 만든다. 최신 main CI가 실패했으면 그 원인부터 본다.
2. lock에 맞춘다: `uv sync --extra dev`, `npm ci`.
3. A(테스트 먼저) → B → C를 커밋하고 push해 PR 1개를 연다. 머지는 사용자가 한다.

## 검증
```bash
cd backend && uv run pytest tests/test_isa_service.py
cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy app/ && uv run pytest --cov=app
```
- 프론트 코드는 바꾸지 않으므로 프론트 검증은 PR CI로 확인한다.
- 모델 변경·마이그레이션·실계좌 주문은 없다.

## 구현 결과 (2026-12-03)
- A·B·C를 `fix/171-tech-debt` 브랜치의 PR 하나로 처리했다. 최신 main CI(#383)는 성공했다.
- A: 새 케이스가 수정 전 코드에서 실패하고 수정 뒤 통과하는 것을 확인했다. 소스에 0x08이 남지 않은 것도 바이트로 확인했다.
- 백엔드: ruff·format·mypy 통과, 4,589 passed(13 skipped), 커버리지 94%. 프론트 변경은 없어 로컬 프론트 검증은 하지 않았다.
- 로컬 환경: 개발 서버가 떠 있어 `uv sync`가 `uvicorn.exe` 잠금으로 실패하면서 `sentry-sdk`만 지워졌고, 개발 서버가 잠시 멈췄다. `sentry-sdk` 3.0.2만 다시 설치해 복구했고, 검증은 별도 가상환경에서 했다. `npm ci`도 같은 이유로 하지 않았다. **의존성 동기화는 개발 서버를 끈 뒤에 할 것** — 다음 `dev.sh` 기동 때 lock에 맞춰진다.
- `\b`를 sed로 넣으면 이스케이프가 깨진다(두 번 잘못 들어갔다). Edit 도구로 고친다.
