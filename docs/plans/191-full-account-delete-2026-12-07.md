# 계획191 — 회원 탈퇴에 "로그인 계정까지 삭제(완전 탈퇴)" 선택

## Context

184 E2 이후 탈퇴는 growlio 데이터만 지운다. nestlio와 함께 쓰는 Supabase 로그인 계정은 남기 때문에, 탈퇴한 뒤에도 같은 이메일·비밀번호로 로그인되고 빈 계정이 새로 생긴다(사용자 실기기 확인, 2026-12-07). nestlio를 함께 쓰더라도 완전 탈퇴를 원하는 사용자가 있을 수 있어 선택지를 추가한다(사용자 요청).

## 변경

- `AccountDeleteRequest.delete_login_account`(기본 False — 기존 동작 유지)
- 응답을 204에서 `AccountDeleteResponse{login_account_deleted}`(200)로 바꿨다
- **순서: growlio 데이터 커밋 → 캐시 정리 → 로그인 계정 삭제(`auth_service.delete_supabase_user`, 404는 이미 없음으로 성공 처리)**
  - 로그인 계정을 먼저 지우면, 로컬 삭제가 실패했을 때 다시 로그인할 수 없어 자격증명과 잡 대상 데이터가 고아로 남는다
  - 이 순서면 로그인 계정 삭제가 실패해도 결과가 "growlio만 탈퇴"와 같다. `report_handled_failure("account_delete_login_failed")`로 보고하고, 응답 False → 프론트가 "다시 로그인해 한 번 더 탈퇴" 안내를 띄운다
- 탈퇴 메일 문구가 실제 결과(로그인 계정 삭제 여부)를 따른다
- 프론트 `DeleteAccountModal`에 체크박스를 둔다. 선택하면 "Growlio와 nestlio 모두 로그인할 수 없게 됩니다. nestlio에 저장된 데이터는 nestlio에서 따로 정리"로 경고가 바뀐다

## 확인한 것

- 운영 DB에서 `auth.users`를 참조하는 외래키는 `auth.*` 내부 테이블뿐이다(읽기 전용 조회). 로그인 계정을 지워도 nestlio의 `public` 테이블이 연쇄 삭제되지 않는다. nestlio 데이터는 nestlio 쪽에 남는다 — 모달에 안내했다
- 지운 계정의 남은 access token(~1시간)으로 `sync-profile`을 불러도 Supabase 존재 확인에서 401이 나서 계정이 다시 생기지 않는다(plans/61 A5)
- 로그인 세션은 `auth.sessions` CASCADE로 함께 지워진다

## 변경 파일

- 백엔드: `api/v1/auth.py`, `schemas/auth.py`, `services/auth_service.py`, `services/notifications/{email_service.py,email_templates/reports.py}`
- 프론트: `api/auth.ts`, `components/settings/DeleteAccountModal.tsx`
- 테스트: `tests/test_auth_api.py`, `tests/test_auth_service.py`, `__tests__/components.deleteAccountModal.test.tsx`

마이그레이션 없음. 응답이 204에서 200 JSON으로 바뀌었는데, 옛 프론트는 응답 본문을 읽지 않아 호환된다.

## 검증

- 백엔드 ruff·format·mypy 통과, pytest 4778 통과, 커버리지 94.33%
- 프론트 lint·format·typecheck 통과, vitest 2472 통과

## 남은 확인(사용자)

- 테스트 계정으로 완전 탈퇴 → 같은 이메일로 로그인이 거부되는지, nestlio 로그인도 막히는지
