# 계획184 — 개선·고도화 점검 (최근 감사가 덜 닿은 영역: 세금·챌린지·배당·위험·회원·프론트)

## Context

181~183은 적립·추매·스케줄러·증권사 경로 위주였고 183 재감사는 결함 0건이었다. 남은 작업(`docs/remaining-tasks.md`)은 대부분 실계좌·운영 로그·사용자 결정 대기라, 이번엔 **최근 30개 계획이 거의 안 건드린 영역**(세금·챌린지·배당·위험 분석·회원, 프론트 전반)을 새로 봤다.

측정: CI 최근 10회 성공, `npm audit`·`pip-audit` 0건, 무시간대 `date.today()`·`except Exception: pass` 0건, 의존성은 패치 수준만 밀림(Capacitor 9·React 19·TS 7·pandas 3 메이저는 기존 결정대로 보류).

## A. 실버그

- **A1** 마감월에 달성한 수익률·목표 금액 챌린지가 결산에서 완료되지 않음(146 B5 회귀) — 다음 달 1일 결산이 `compute_progress`를 오늘 기준으로 불러 이미 "만료" → 진행률 None → 완료·달성 알림 없음. `compute_progress(as_of_month=)`, 결산 잡은 `prev_month`
- **A2** 지난 연도 세금 요약에 현재 보유의 미실현 손익·손실수확 추천·대주주 경고가 섞임 → 지난 연도는 스냅샷 행을 읽지 않는다(실현분·배당·이자만)
- **A3** 손실수확 관문이 미실현 손실에 상쇄돼 추천이 사라짐(실현 이익 1,000만·미실현 −800만 → 관문 0) → 관문은 손실 종목을 팔기 전 과세 이익 `실현 + Σ(미실현 이익 종목) − 공제`. 응답의 양도세 추정은 기존 정의 유지
- **A4** FDR/pykrx 배당 조회 예외가 "배당 없음"으로 긴 TTL 캐시 → 예외 경로만 `_failed_div()`(fetch_failed)

## B. 중간 위험

- **B1** 배당 Yahoo 조회가 공용 yfinance 세마포어를 우회 → `run_yf_bounded`
- **B2** 위험 분석이 합산 제외 계좌 포함(지수 집중도·자산탭과 기준 불일치), 지수 분류 실패가 경고 로그만, 시세 부족·분류 실패 결과도 1시간 캐시 → `include_in_total` 필터, `report_handled_failure`, `TTL_RISK_ANALYSIS_DEGRADED`(5분)
- **B3** 연도별 배당 수령 막대에 합산 제외 필터 없음(같은 화면 올해 합계와 어긋남) → 필터 추가
- **B4** ISA 손익이 DIVIDEND만 합산(안내는 "배당/이자") → INTEREST 포함
- **B5** 시작 전(미래 `start_month`) 입금 챌린지에 25일 독려·배지 → 독려 잡·요약 쿼리에 시작월 가드. 생성은 스키마, 수정은 서비스에서 `deadline_month < start_month` 거부
- **B6** 세금·배당 API의 `account_id` 소유권 미검사(데이터 유출은 없음 — 404 규칙·임의 UUID 캐시 키 증식) → `_account_deps.check_optional_account`
- **B7** 지난 연도 해외 실현손익의 "미지원 계좌"를 현재 보유로 판정 → 지난 연도는 그해 스냅샷 이력만

## C. 프론트

- **C1** 앱을 켠 채 받은 푸시가 빨간 오류 토스트·오류 진동(기본 type `error`) → `info`. `fmtUsdPrice`가 금액에도 쓰이는데 콤마 없음, `fmtUsd` 음수 `$-50` → 콤마·`-$50`. 비밀번호 재설정 링크가 만료·사용됨이면 "확인 중" 무한 → URL `error`/`error_code` 읽기 + 8초 시간 제한. 전체 갱신 상태 조회 3연속 실패 시 안내·무효화 없이 종료 → idle 종료와 같게. 입출금 변경 뒤 인사이트 미갱신 → 프론트 `invalidateTransactionData`·백엔드 `_invalidate_tx_caches` 둘 다 `insights`
- **C2** 접근성: `<tr onClick>`만 있던 행(보유 종목 펼치기·거래 폼 보유 종목 참고)에 셀 안 버튼(`aria-expanded`), 배당 종목 검색 결과 `li`에 role·키보드, 보유 종목 참고의 중첩 스크롤 → "N개 더 보기", 거래 목록 "수정/삭제" 버튼 이름에 날짜·유형·금액(`txRowLabel`), 오류 토스트 6초 + 닫기 버튼
- **C3** "더 빨리 달성하려면?" 추천 계산 중·실패 안내, 낙폭 추매 설정·규칙 모달과 챌린지 폼 모달 lazy(zod 청크)

## D. 테스트 보강

`deadline_passed`(미 동부 16시 경계)·`is_domestic_listed`·`future_value_monthly` 경계값(`tests/test_untested_pure_helpers.py`). 커버리지 실행에서 lazy 모달 첫 로드가 `findBy` 기본 대기(1초)를 넘어 가끔 실패하던 테스트(낙폭 추매·챌린지·추가 환전)는 모달을 `beforeAll`로 미리 받는다

## E. 사용자 결정 (2026-12-07)

- **E1** 배당 목표 "달성" 알림은 예상 연배당이 아니라 **올해 실수령** 기준(`_GoalSpec.current_key="annual_dividends_received"`). 화면 진행률(예상치)은 그대로
- **E2** 회원 탈퇴는 **growlio 데이터만** 삭제 — nestlio와 공유하는 Supabase 로그인 계정은 유지(`delete_supabase_user` 제거). 같은 계정으로 다시 로그인하면 로그인·`/me` 401 경로의 `sync-profile`이 빈 계정을 새로 만든다. 탈퇴 모달·메일 문구에 안내

## 하지 않는 것 / 이관

- **배당 내역 `ticker`에 종목명·종목코드 혼재**: `TransactionModal` 경로는 이름, `TransactionForm` 경로는 코드를 저장한다. 백엔드 종목별 집계는 보유 종목만 이름→코드로 정규화한다. 코드로 통일하면 내역·최근 입출금 화면이 코드("005930")로 보여 표시 방식(코드→이름 조회)을 함께 정해야 한다 → remaining-tasks P4. 두 입력 폼 통합도 같이 볼 것
- 토스 해외 market `"US"` 표시: 동기화 때 NYSE/NASDAQ/AMEX로 확정돼 해당 없음
- 해외 주가 알림 목표가 원화 저장: 기존 P4 결정 대기
- 모의 계좌 배당의 금융소득 포함, 연금 납입의 ISA 이전 구분, XIRR 조기 수렴 범위 검사, 연말 절세 리마인더 보충, 이번 달 계좌 필터와 무관한 연간 합계 카드, 해외 여행 중 기기 시간대 날짜: 영향 작거나 확신 낮음
- `KONEX`가 `DOMESTIC_MARKETS`에 없음(`is_domestic_listed`) — ETF 분류 경로라 실영향 없음, 기록만
- 커버리지 실행에서 `AnalysisPanel` 테스트가 부하에 따라 가끔 실패(단독 통과) — 같은 lazy 대기 유형일 가능성

## 남은 확인(사용자)

- 탈퇴 → 같은 이메일로 다시 로그인 → 빈 계정 생성·nestlio 로그인 유지(실기기/운영)
- 다른 기기에 남은 access token(최대 1시간)이 탈퇴 직후 빈 계정을 다시 만들 수 있다 — 로그아웃은 global이라 refresh token은 끊긴다

## 변경 파일

- 백엔드: `api/v1/{auth,tax,dividends,transactions,_account_deps}.py`, `jobs/{challenge_monthly_wrap,challenge_deposit_reminder,goal_achievement}.py`, `schemas/challenge.py`, `services/{auth_service,challenge_service,risk_service}.py`, `services/tax/{tax_service,isa_service,overseas_realized_service}.py`, `services/dividend/{sync_sources,fetcher,plan_service}.py`, `services/notifications/email_templates/reports.py`, `utils/cache_keys.py`
- 프론트: `components/{Toaster,assets/TransactionForm,assets/TransactionHistoryTab,assets/TransactionList,assets/TransactionTickerField,assets/stockHoldings/StockHoldingsDesktopTable,invest/ChallengeSection,invest/DipBuyCard,invest/GoalTimelineCard,settings/DeleteAccountModal}.tsx`, `constants/transaction.ts`, `hooks/{usePushNotifications,useSyncAllWatcher}.ts`, `pages/ResetPasswordPage.tsx`, `utils/{format,queryInvalidation}.ts`

마이그레이션 없음.

## 검증

- 백엔드 ruff·format·mypy 통과, pytest 4732 통과, 커버리지 94.22%. A1~A3·B7·E1 새 테스트는 수정 전 코드에서 실패 확인
- 프론트 lint(`--max-warnings 0`)·format·typecheck 통과, vitest 2465 통과(커버리지 실행 3회 중 2회 전부 통과, 1회는 무관한 기존 테스트 부하 흔들림)
