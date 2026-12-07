# 계획195 — 전체 기술부채 재점검 (2026-12-07)

## 측정

| 항목 | 결과 |
|---|---|
| CI(main 최근 10회) | 전부 성공 |
| 보안 감사 | `pip-audit` 0건, `npm audit`(운영·전체) 0건 |
| 원격 브랜치 | 머지 안 된 브랜치 0, 정리 대상 0 |
| 의존성 | 패치·마이너만 밀림(Dependabot 처리 범위). 메이저(Capacitor 9·React 19·TS 7·pandas 3·plugin-react 6·dateutil 4)는 기존 보류 결정 그대로 |
| 백엔드 금지 패턴 | 무시간대 `date.today()`/`datetime.now()` 0, `except …: pass` 0, 서비스의 `HTTPException` 0, `# noqa` 0, `type: ignore` 2, TODO 0. yfinance·pykrx 호출은 전부 공용 세마포어·`quiet_pykrx` 경유 |
| 프론트 금지 패턴 | `invalidateQueries` 직접 호출·queryKey 하드코딩·`localStorage` 직접·12px 미만 글자·UTC 날짜 자르기·`@sentry/react` 직접·`randomUUID`·`window.Capacitor`·`any`·`@ts-ignore` 모두 0, `eslint-disable` 6 |
| 문서 목록 드리프트 | 백엔드 서비스·라우터·잡, 프론트 훅·common 목록과 실제 파일이 일치 |
| 큰 파일 | 백엔드 600줄↑ 6개(최대 682), 프론트 500줄↑ 3개(최대 573) — 130 분할 이후 큰 변화 없음 |
| 커버리지 | 백엔드 94.3%, 프론트 85% |

코드 결함으로 이어지는 부채는 나오지 않았다. 남은 부채는 **사용자가 직접 쓰는 경로의 테스트 공백**과 **Sentry 보고 누락 1건**이다.

## 처리

- **A1** 리밸런싱 알림 "테스트 발송"(`rebalancing/alert_test.py`)이 분석·메일 실패를 `logger.error`로만 남겼다. 그래서 Sentry에 가지 않았다(백엔드 규칙: structlog는 stdlib logging을 거치지 않는다). 분석이 실패하면 빈 목록으로 발송되는데도 알 수 없었다 → `report_handled_failure`로 보고. 앱 전체 AST 점검에서 같은 유형은 이 2곳뿐이었다(헬스체크 DB 실패는 외부 핑이 503으로 감지, `http_client`는 호출부가 예외 처리, scipy 미설치는 대체 경로라 유지)
- **A2** 테스트 보강(커버리지):
  - `alert_test.py` 33% → 100%
  - 시장 신호·전술 메일 템플릿 40% → 보강(포트폴리오 이름 escape, 사유 목록, 기본 문구)
  - 배당 종목 입력 `TransactionTickerField` 2% → 91%
  - 입출금 모달 `TransactionModal` 27% → 58%(배당은 코드+이름 전송, 입금은 종목 없음, 금액 없으면 저장 안 함 — 계획186 경로)

## 그대로 둔 것

- `Toaster`의 자동 닫기 `setTimeout`은 정리하지 않지만 앱 루트에 한 번만 마운트돼 언마운트 뒤 상태 변경이 없다
- `frontend/android/gradlew.bat` CRLF는 `.gitattributes`의 `-text` 지정(의도)
- 커버리지 0%인 `PortfolioExecutionTab`·`TaxOptimizationCard`는 실제로 쓰이는 작은 컴포넌트(30여 줄)다 — 다음 감사 후보
- 증권사 인증 모듈 커버리지 67~78%는 토큰 발급 실패 분기다. 실계좌 응답 형태가 확정된 뒤에 보강하는 편이 맞다
- 첫 커버리지 실행에서 프론트 테스트 파일 2개가 부하로 흔들렸다(재실행 2회 연속 전부 통과 — 184에 기록된 lazy 모달 대기 유형)

## 변경 파일

- 백엔드: `services/rebalancing/alert_test.py`, 테스트 `tests/test_rebalancing_alert_test_send.py`·`tests/test_email_templates_market_signal.py`(신규)
- 프론트: 테스트 `__tests__/components.transactionTickerField.test.tsx`·`__tests__/components.transactionModal.test.tsx`(신규)

마이그레이션 없음.

## 검증

- 백엔드 ruff·format·mypy 통과, pytest 4792 통과, 커버리지 94.57%
- 프론트 lint·format·typecheck 통과, vitest 2482 통과(커버리지 실행)
