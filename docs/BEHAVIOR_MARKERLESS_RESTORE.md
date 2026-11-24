# 원문 결속이 있는 marker 없는 응답 복원

## 기준과 범위

- 직접 기준: `e2b99f3da521dc46f1b47e00bb01dadd5ed930ee`.
- 제품 조상: `002a8f467ac0eea7877c6e8e1a7b35b0f1a79c2b`.
- d9c789e 이후부터 a153223 직전까지의 실제 분석 메시지 생성식은
  `dailyBackendSource`를 보존하지만 `proposalView`는 저장하지 않는다.
- 기존 방문 결속, 인증 세대 검사, source별 중복 제거, 원본 세션 저장 구조를 재사용한다.
- ID 없는 COMP01 FAIL과 legacy 정책/Safe Mode 채택 HOLD는 해결 범위 밖이다.

## 서버의 긍정적 근거

`read_source_display`는 인증된 사용자/활성 대화/사용자 원문을 함께 조회한다.
원문에 대한 완료 ChatRequest 하나, 연결 assistant, 요청 ID, 응답의 대화/원문 ID,
원문 해시와 응답 본문 일치가 필요하다. 복수 Recommendation은 항상 409다.

- `ADOPTED`: 정확히 하나의 추천 및 assistant의 recommendation_id 연결이 필요하다.
  기존 get_recommendation/verify_completed_sealed_chat의 공개·Receipt·목적·revision 검사를 적용한다.
- 일반 응답: DB에 서버가 저장한 lv3/NONE 또는 lv4의 명시적인 비추천 판단
  (NO_RECOMMENDATION/NEEDS_INPUT/VALIDATION_REJECTED/TECHNICAL_FAILURE),
  서버 권한 sidecar, 비제안 응답, 추천 연결 부재가 모두 필요하다.
  원문 목적별 사용권과 기존 봉인/현재 Daily revision 검사를 적용한다.
- 추천 0건 자체는 일반 응답의 증거가 아니다. 판단/권한 정보 누락, 미완료,
  모순된 연결, 알 수 없는 판단은 409다. 본문을 반환하지 않는다.

응답의 추가 공개 필드는 `content_role: proposal | response`뿐이다.
`restricted`는 서버의 공개 제한, 404/409/500/통신 실패는 확인 불가로 구분한다.
일반 응답 판정은 자연어 사실 검증이나 활동 완료 인증이 아니다.

## 클라이언트

원문 ID가 있는 복원 assistant는 marker와 무관하게 조회 전부터 본문 대신 안내를 표시한다.
확인되면 서버의 본문만 투영하고, 서버 역할이 proposal인 경우 기존 제안 안내를 표시한다.
일반 응답에는 제안 안내를 붙이지 않는다. 조회 실패를 명시적 제한으로 바꾸지 않는다.
일반 응답도 조회를 기다리므로 안내 문구는 '이전 제안'에서 '이전 응답'으로 변경했다.
원본 sessions/AsyncStorage는 표시 투영으로 수정하지 않는다.
ID 없는 메시지는 이 변경으로 새롭게 가리거나 복구하지 않는다.

## 집중 증거와 실행 방법

외부 증거 폴더: `C:\Users\qmzx3\AppData\Local\Temp\noie-c-behavior-markerless-restore-20261124-1`.

- `backend/evals/markerless_restore_tests.py`: M01~M15. 실제 RAM SQLite, /chat 및
  in-process ASGI GET, 소유권/복수 후보/완료 결속/목적 제한/Daily 정정·철회/읽기 무쓰기.
  과거 DTO는 봉인 전에 marker를 제외하고, COMP01은 해시 고정된 과거 생성 함수로만 seed한다.
  현재 공개 Guard의 성공값을 Mock하지 않는다. 모델·분석 입력만 합성한다.
- `mobile/tests/restoredProposal.test.cjs`: 실제 과거 App 객체 생성식과 현재 저장/복원,
  API client, effect closure, 화면 컴포넌트에 실제 ASGI 응답을 연결하는 12개 계약.
  전체 React mount/브라우저가 아니며, 명시적 재전송의 UUID는 테스트에서 고정한다.
- M11의 최초 추가 회귀는 존재하지 않는 pending 상태를 사용해 CHECK 오류를 냈다.
  원본 로그를 보존하고 유효한 failed 상태로 Fixture만 고쳤다. Guard는 변경하지 않았다.
- 최초/중간 결과를 합산하지 않는다. 최종 수용 자료는 REPORT/EVIDENCE에 개별 지정한다.

Backend는 기존 Python으로 `markerless_restore_tests.py --output <새 폴더>
<기존 safe-mode 증거 폴더>`를 실행한다. 필요 시 뒤에 정확한 test_M 이름을 지정할 수 있다.
Client는 `NOIE_C_TEST_OUTPUT`(results 하위 폴더 포함), `NOIE_RESTORE_FIXTURE`(Backend 결과 폴더),
`NOIE_RESTORE_FIXTURE_SHA256`, `NOIE_HISTORICAL_FORMAT`(기존 FORMAT_EVIDENCE.json),
`NOIE_HISTORICAL_FORMAT_SHA256`를 명시하고 Node로 테스트를 실행한다.
검증된 입력 파일의 해시를 고정해야 하며, 기존 결과 폴더를 덮어쓰지 않는다.

## 잔여 범위

원문 ID가 있어도 완료 요청/판단/권한 근거가 없으면 공개할 수 없다.
ID 없는 COMP01의 기존 FAIL은 보존한다. legacy 정책 결정과 Safe Mode 채택은 HOLD다.
새 모델/LLM/DB 스키마/API/실행/승인 경로는 추가하지 않았다.
실제 HTTP 서버/브라우저/PostgreSQL/iPhone은 NOT_RUN이다.
Behavior HOLD, Daily HTTP·Web 기존 PASS, Daily 전체 PARTIAL/Native HOLD,
GP24 기존 PASS, Frozen7 NOT_RUN, N12/B-7 HOLD, Release BLOCKED 및 배포 금지를 유지한다.
