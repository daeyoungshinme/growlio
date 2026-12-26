# 계획 267 — 계획 › 적립 계획 탭 정리·통합 (2026-12-26, 프론트만)

## 문제

적립 계획 탭에 블록 11개가 쌓여 있고 같은 정보가 반복됐다.

- "만약 이렇게 바꾸면?" 계산이 세 군데에 있었다: 추이 차트의 "보수·공격 시나리오 비교" 토글, 목표 달성 전망의 "더 빨리 달성하려면?", 별도 카드 "목표 시나리오 비교"(261 F)
- 절약 복리 시뮬레이터는 내 목표와 무관한 일반 계산기였고 시나리오 비교와 계산이 겹쳤다(150 E3 보류)
- 설정 요약은 7칸에 버튼이 2개(가이드로 설정·설정 편집, 150 E3 보류)였다
- 달성률 표가 둘(연별, 월별 접힘)이었다
- 은퇴 생활비 카드는 표 2개까지 늘 펼쳐져 길었다

사용자 결정(2026-12-26): 시나리오는 한 카드로 통합(차트 토글 삭제), 시뮬레이터는 삭제(261 G의 사용 기록을 기다리지 않음), 낙폭 추매는 그대로, 설정 버튼은 하나로, 설정 요약은 4칸으로, 연별·월별 표는 하나로, 은퇴 카드는 간소화. 백엔드·API·DB는 바꾸지 않는다.

## 정리 후 구성

설정(4칸·버튼 1개) → 자동매수 배너 → 추이 차트 | 목표 달성 전망 + 달성률 표(연별/월별, 접힘) → 목표 시나리오(접힘) → 은퇴 생활비(간소화) → 낙폭 추매(그대로, `#dip-buy` 유지)

## 배치 A — 시나리오 통합·시뮬레이터 삭제 (PR 1)

- 차트: 보수·공격 토글·곡선·시나리오별 달성 월 삭제. `dcaScenarioProjection`의 `buildScenarioCurve`·`scenarioReturns` 삭제(`monthsToReachGoal`·`monthAfter`는 시나리오 비교·배당 계획이 씀)
- 목표 달성 전망의 앞당기기 섹션 → `invest/scenario/AccelerationScenarios`. "목표 시나리오" 카드(`ScenarioCompareCard`)가 위에 앞당기기, 아래에 직접 비교를 그린다. 설정값이 비면 직접 비교만 숨긴다
  - 추천(`goalRecommendationOverallQuery`)은 카드를 펼쳐 마운트될 때만 조회한다(`CollapsibleCard`는 닫히면 자식을 그리지 않는다). 예전의 "시나리오가 없으면 바로 조회" 예외는 섹션 노출이 추천에 달려 있어서였는데, 이제 카드는 늘 보이므로 필요 없다
  - 계측 키 `tool:시나리오 비교`는 그대로 둔다(261 G 판단 재료가 이어지게)
- 시뮬레이터: `SavingsSimulatorCard`·`constants/savingsPresets`·`summarizeSavings`, `savingsProjection`의 시뮬레이터 전용 함수 삭제. `monthlyRate`는 남긴다(시나리오·은퇴 계산, 백엔드 `monthly_rate`와 같은 식)

## 배치 B — 설정·달성률 표·은퇴 카드 (PR 2, A 위 스택)

- 설정 버튼 하나: "설정 편집"이 미설정이면 마법사, 설정됐으면 편집 모달. 편집 모달의 "가이드로 다시 설정"은 `useGoalSettings.switchToWizard` — 고치던 값을 그대로 들고 1단계로 넘어가므로 닫기 확인을 거치지 않는다
- 설정 요약 4칸(월 적립액·목표 연수익률·목표 금액·연간 입금 목표). 투자 시작일·시작시점 자산·은퇴 목표시점은 편집 모달에서만
- 달성률 표 하나(`invest/AchievementSection`, 연별/월별 전환, 기본 접힘, 접힘 힌트는 최근 달 달성률). `YearlyAchievementTable`·`MonthlyAchievementTable` 삭제
- 은퇴 카드: 필요 자금 2칸·물가 반영 안내·지금 계획과 비교만 늘 보이고, 물가별 생활비·물가 민감도·가정 설명은 "자세히 보기"(저장 키 `growlio:invest:retirementDetailOpen`, 기본 접힘). 카드 자체는 기본 펼침 유지

## 남는 것

- 화면 확인(실데이터·375px 모바일)은 사용자 확인 대기 — 자동 테스트만 돌렸다
- 옛 저장 키(`growlio:invest:savingsSimulatorOpen`·`growlio:goalTimeline:fasterOpen`)는 읽는 곳이 없어 그대로 남는다(무해)

## 검증

- `npm run lint -- --max-warnings 0` · `format:check` · `typecheck` · `test`(Windows는 `D:\project\growlio\frontend` 대문자 경로)
- 화면: 카드 순서, 시나리오 카드를 펼친 뒤에만 `/goal-recommendation` 요청, 연별/월별 전환, 은퇴 "자세히 보기", 미설정 계정의 "설정 편집" → 마법사, `?tab=적립 계획#dip-buy` 진입 스크롤
