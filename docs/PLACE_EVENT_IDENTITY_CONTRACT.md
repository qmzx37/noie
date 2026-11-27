# PlaceEvent 직접 연결: 구현 범위와 설계 승인 경계

## 기준과 상태

- 기준: `eac7886b6319d365887c30e3e23d865539e1250f`.
- 읽기 제품 커밋: `2a41dfb939e5360059d0aafa5b2d53c65b8fb17f`.
- Branch: `dev/noie-d1-place-experience-20261127`.
- Worktree: `C:\Users\qmzx3\noie-worktrees\d1-place-experience-20261127`.
- 기존 E02 문자열 FAIL과 S01 의미 보존 PASS는 별도 유지한다.
- 이번 제품은 **읽기 준비 단계만** 구현한다. Place 심화 전체는 PARTIAL이다.
- 영속 연결·별칭 쓰기·연결/보고 정정·정정 이후 구체적 추천은 미완료다.

## 구현한 제품 경로

```text
실제 /chat의 PlaceEvent
  → 원문·Action·완료 결과·목적별 사용권한 확인
  → 기존 사용자 승인 kind=place Identity 후보 조회
  → 사용자가 지정한 정확한 ID의 읽기 미리보기
```

### 후보 조회

`POST /place-events/{place_event_id}/identity-candidates`

입력: `request_message_id`, `query`.

- 최초 PlaceEvent와 요청 Message는 모두 인증된 같은 사용자에게 속해야 한다.
- 원문은 활성 대화의 사용자 Message여야 한다. 서로 다른 대화도 정확한 ID와 동일 소유자로만 확인한다.
- versioned Place 원문 hash와 args hash, 현재 Action·완료 결과의 PlaceEvent ID를 재검증한다.
- 구형 hash 없는 보고는 근거를 추측해 채우지 않고 409로 보류한다. 기존 owner GET은 변경하지 않는다.
- Object 최초 생성의 기존 사용자 선택·승인·원문 해시·결과 ID를 재사용하여 검증한다.
- 현재 이 계약으로 검증 가능한 `kind=place`, revision=1의 최초 생성 상태만 조회한다.
- 검색은 승인된 최초 Alias와 연결된 최초 Mention 이름을 힌트로 사용한다.
  같은 ID의 원문명과 사용자 별칭으로 조회할 수 있지만, 이름만으로 PlaceEvent를 연결하지 않는다.
- 동명이면 여러 후보를 반환하고 임의 선택하지 않는다. 최대 25개, lookahead 1개와 `search_complete`를 제공한다.
- 반환값은 최소 ID·이름·revision·hash이다. 원문 전체, 내부 감사 metadata, 승인 토큰은 반환하지 않는다.

### 선택 미리보기

`POST /place-events/{place_event_id}/identity-preview`

입력: `request_message_id`, `identity_id`, `expected_identity_revision`,
`expected_source_digest`, `expected_target_digest`.

- 처음 보고와 요청 원문, 대상 Identity·Alias·Link 및 승인 결과의 현재 snapshot을 각각 비교한다.
- source/target hash는 현재 읽은 내용을 묶는 값이다. 서명 토큰·사용자 승인·실행 영수증이 아니다.
- 조회마다 현재 권한·원문·revision을 재검증한다. 전역 캐시나 오래된 ORM 객체를 DB 사실로 쓰지 않는다.
- `state=preview_only`, `approval_required=true`, `can_execute=false`, `persisted_link=false`다.
- 새 Link·Alias·Action·PlaceEvent를 만들지 않는다. 기존 원문/감사 이력도 변경하지 않는다.
- 이 응답을 Gateway의 실행 가능 Tool로 등록하거나 자동 승인 근거로 사용하지 않는다.
- 실제 별칭 변경·대표명 변경·재연결은 아직 지원하지 않는다.

현재 새 경로는 이 API로 호출한다. 모바일 UI, 자연어 후보 선택, Orchestrator의 신규 연결 Tool 호출은
아직 연결하지 않았다. 사용자 Message의 role/소유권과 저장된 보고의 결속을 확인하는 것이며,
모든 자연어의 실제 화자·방문 사실을 새로 판정하는 기능은 아니다.

목적 제한은 보수적으로 `RECOMMENDATION`을 적용한다. 사용자가 소유하더라도 이 목적에 제한된
원문은 미리보기에 쓰지 않는다. 향후 관리용 접근과 모델 추천용 접근을 구분할 별도 정책이 필요하며,
현재 owner GET 권한을 LLM 전송 권한으로 확대하지 않는다. Object 기능 flag가 OFF면 503이다.

## 실제 수정과 재현 결함

- `agent/place_identity_read.py`: strict 요청/공개 DTO, 원문·승인 결과 검증, 검색 및 미리보기.
- `agent/place_event_router.py`: 기존 Place router에 두 읽기 경로 추가. 오류 응답은 고정 문구로 제한.
- `agent/place_event_service.py`: 기존 SELECT의 `populate_existing=True`로 ORM 값을 새 DB 결과로 갱신.
- `evals/place_identity_preview_tests.py`: RAM·ASGI의 실제 /chat 및 승인 API로 준비한 데이터에서 집중 검증.

새 조회 경로가 없던 기준 제품에서 PV01은 실제 404로 FAIL했다. 이는 신규 기능의 미구현 경계이지
기존 Place 전체가 결함이었다는 뜻은 아니다. 새 경로에서는 같은 후보 조회 Assertion이 PASS한다.

PV07/PV08은 제한된 원문을 공개하지 않았지만 409를 반환했다. 권한 제한을 MemoryUseDenied로
분류하여 같은 Assertion의 403으로 수정했다. PV16도 소유한 대상의 원문 손상을 내부 Object 404와
구분하여 새 Place 경계에서 409로 처리했다. 타 사용자/없는 대상의 404는 그대로다.

PV20에서는 장기 ORM 세션이 DB의 변경된 metadata를 놓쳤다. 기존 getter의 SELECT에
`populate_existing=True`만 추가하여 동일 Assertion에서 거부하도록 수정했다. 추가 SELECT나
보안 검사 생략은 없다. 이 검증은 ORM 최신성 대조이며 PostgreSQL 독립 연결 동시성 PASS가 아니다.

## 검증 대응표

원본 실행 경로 접두사: `%TEMP%\noie-d1-place-deepening3-20261127-`.
각 ID는 `place_identity_preview_tests.py` 범위의 계약이다. 기존 Proposal View PVxx와 다른 검증이다.

| ID | 결과 | 검증 대상 | 채택할 실행 |
|---|---|---|---|
| PV01 | PASS | 정확한 기존 Identity 후보/미리보기, 반복 읽기 동일 값 | 13-stale-after |
| PV02 | PASS | 동일 label의 다른 ID를 합치거나 임의 선택하지 않음 | 10-final-contracts |
| PV03 | PASS | 타 사용자 Place/Identity/요청 원문, 없는 대상 거부 | 10-final-contracts |
| PV04 | PASS | 선택 요청 Message 변경 거부 | 10-final-contracts |
| PV05 | PASS | 최초 Place 원문 변경 거부 | 10-final-contracts |
| PV06 | PASS | stale revision·무승인 Alias 변조 거부 | 10-final-contracts |
| PV07 | PASS | 제한된 Place 원문 거부 | 10-final-contracts |
| PV08 | PASS | 제한된 Identity 원문 후보 제외·직접 미리보기 거부 | 10-final-contracts |
| PV09 | PASS | assistant/없는 Message, 자기 선언 추가 필드 거부 | 10-final-contracts |
| PV10 | PASS | stale target digest 거부 | 10-final-contracts |
| PV11 | PASS | 최초 언급명과 승인 별칭이 같은 ID로 조회됨 | 10-final-contracts |
| PV12 | PASS | 잘못된 Place 실행 결과 ID 거부 | 10-final-contracts |
| PV13 | PASS | 저장된 원문 결속 hash 누락 거부 | 10-final-contracts |
| PV14 | PASS | Object Identity flag OFF 보류 | 10-final-contracts |
| PV15 | PASS | 인증 없는 요청 거부 | 10-final-contracts |
| PV16 | PASS | 대상 Identity 최초 원문 변경 거부 | 10-final-contracts |
| PV17 | PASS | 읽기 실패 500 후 같은 미리보기 복구 | 10-final-contracts |
| PV18 | PASS | 실제 /chat 방문 보고를 원천으로 미리보기 | 11-visit-context |
| PV19 | PASS | 현재 장소 보고 원천, 미리보기 후 resolver 불변·Alias로 대체하지 않음 | 11-visit-context |
| PV20 | PASS | stale ORM 값 대신 현재 snapshot으로 변경 거부 | 13-stale-after |
| PV21 | PASS | 다른 소유 대화의 정확한 요청 ID 결속·이전 요청 digest 거부 | 15-previous-conversation |

고유 신규 21 PASS는 위의 서로 다른 실행을 조합한 결과다. 17건은 10-final-contracts의 같은 실행이다.
그 이전 중복 PASS를 더하지 않는다. 수정 전/중간 FAIL도 원본 폴더에 그대로 보존한다.
기존 owner GET T07은 getter 변경 뒤 14-get-regression에서 별도 1 PASS했다.
모든 읽기 API는 DML 0과 전체 테이블 fingerprint 불변을 검사했다. seed 단계에서는 기존 API로
명시 생성/승인한 Daily·Activity·Mention·Identity·Alias·Link가 있다. 이를 새 읽기 경로의 쓰기로
계산하거나, 반대로 작업 전체의 DB 쓰기 0건이라고 말하지 않는다. Recommendation·Goal Progress는 0건이다.

모델은 합성 routing/reply다. Identity의 종류·별칭은 사용자가 기존 API에서 명시 선택/승인했다.
이것은 실존 장소/방문에 대한 외부 검증이나 실제 모델 자연어 이해 PASS가 아니다.
읽기 실패 복구는 영속 Link의 rollback/finalize-loss/concurrency 검증을 대신하지 않는다.

## 왜 영속 연결에 새 관계가 필요한가

현재 `ObjectMentionIdentityLink.mention_id`는 NOT NULL FK로 ObjectMention을 가리킨다.
ObjectMention의 `activity_id`도 NOT NULL FK다. PlaceEvent ID를 그 자리에 넣을 수 없으며,
가짜 Activity/Mention 생성이나 metadata의 임시 mapping으로 대신하면 원문·승인 책임을 훼손한다.

기존 Thing 전용 alias/link/transition receipt를 Place용으로 무조건 허용하지 않는다.
현재 non-Thing 최초 생성 검증은 revision=1을 요구한다. 새 Alias 이후의 이력 검증과 최초 생성
재전송을 보존하려면 Place에 한정된 정식 receipt/history 계약도 필요하다.

### 승인 요청안 A: PlaceEventIdentityLink 관계

**설계 제안이며 모델·Migration은 아직 만들거나 적용하지 않았다.**

기존 ObjectIdentity·ObjectAlias·Message·AgentAction을 재사용하고, 다른 출처를 연결할 관계만 추가한다.

- `id`, `user_id`, `place_event_id`, `identity_id`, `agent_action_id`와 RESTRICT FK.
- `revision`, `supersedes_link_id`, `status(active/superseded/retracted)`, `basis=user_confirmed`, timestamps.
- Action당 1효과 UNIQUE, PlaceEvent/revision UNIQUE, supersedes UNIQUE, PlaceEvent당 활성 Link 1개 제약.
- 기존 Gateway·확인·Executor에서 최초 보고 hash, 요청 원문 hash, 이전 Link revision,
  대상 Identity revision 및 변경 전후 snapshot을 검증하고 User→PlaceEvent→대상 순서로 잠근다.
- 승인 전 domain Link 쓰기 0건. 승인된 같은 Action은 동일 효과·영수증을 반환한다.
- 승인 검증은 before head를, 완료 응답·캐시는 실제 after head를 사용한다. 미리보기 v1 hash를
  실행 승인으로 받아들이지 않는다. 사실 귀속이 불명확한 원문은 관계 선택으로 사실 확정하지 않는다.
- 잘못된 연결 정정은 해당 PlaceEvent의 Link만 대체한다. 다른 경험·Alias·속성을 이동하지 않는다.
- SourceBinding에는 현재 Link head/revision을 snapshot으로 결속하여 과거 봉인 응답을 무효화한다.
- 후보가 없으면 새 Identity 생성도 명시 승인 작업이어야 한다. ObjectIdentity(kind=place)와
  ObjectAlias는 재사용하고, 새 Place 출처 계약의 Action이 최초 Link와 함께 원자적으로 생성한다.
  기존 `create_object_identity_from_mention`에 가짜 Mention을 주입하지 않는다. 신규 Place 출처와
  기존 Activity 출처의 최초 생성 영수증을 모두 구분해 검증해야 하며, 자동 생성은 금지한다.
- 별칭 추가·대표명 변경은 기존 ObjectAlias 모델을 사용한다. Place 전용 이력 검증을 정식으로
  확장하되 Thing 정책을 완화하지 않고 최초 생성 receipt 재전송을 유지해야 한다.

대안은 ObjectMention의 출처를 Activity 또는 PlaceEvent로 일반화하는 것이다. 하지만 activity_id
nullable 변경, 새 FK 및 배타 제약, 기존 Activity/Object 검증 전반이 영향을 받으므로 이보다 넓다.
최소 다음 구현 단위로는 A의 직접 관계를 먼저 승인받는 것을 추천한다. 임의 자동 병합은 없다.

## 왜 Place 보고 정정은 별도 이력이 필요한가

PlaceEvent에는 승인된 fact revision, 철회 상태, 이전/이후 projection 관계가 없다.
기존 Daily revision은 Daily FK·효과를, Memory supersedes는 파생 Memory를 소유한다.
Place 정정을 위해 가짜 Daily를 만들거나 Memory 목적 제한을 사실 정정으로 가장하지 않는다.

### 승인 요청안 B: PlaceReportRevision 관계

**별도 설계 제안이며 아직 적용하지 않았다.**

- `id`, `user_id`, `place_event_id`, `agent_action_id`, `previous_revision_id`, revision, timestamps.
- formal operation: `correct_report`, `change_preference`, `withdraw`.
- 원문은 수정하지 않고, 정정 요청 Message 및 검증된 span/구조화 projection을 정식 revision으로 보존.
- Action당 효과 UNIQUE, PlaceEvent/revision UNIQUE, 이전 revision 분기 방지 및 stale head 거부.
- `correct_report`: 잘못된 보고의 해당 부분만 대체. Link 변경과 별개다.
- `change_preference`: 새로운 명시적 현재 선호와 과거 유효 선호/경험을 구분. 경험 자체를 삭제하지 않는다.
- `withdraw`: tombstone으로 현재 활용을 막되 owner 감사 이력은 보존. 자동 복구하지 않는다.
- 승인된 effective projection을 Place 조회·현재 resolver·Lv4·Recommendation이 공통으로 읽고,
  Evidence/SourceBinding/캐시에는 fact head와 Link head를 함께 결속한다.
- 현재 장소의 시간 유효성·목적별 원문 제한은 계속 적용한다. Alias나 방문으로 현재 위치/선호를 추론하지 않는다.
- 실제 승인·rollback·finalize-loss·재전송 검증은 이 관계가 승인·구현된 뒤 수행한다.

## 정정된 경험의 구체적 추천

현재는 직접 Link/정정 이력이 없으므로 대표 전체 흐름을 합성 연결 행으로 꾸미지 않았다.
연결 승인→연결 정정→정정된 경험의 구체적 장소 추천은 **NOT_RUN / 선행 관계 설계 HOLD**다.
S01의 출처 귀속 확인 문구를 구체적 장소 추천 성공으로 세지 않는다.
Suggestion Guard·승인 정책·기존 C-3 표현 계약은 변경하지 않았다.
State·Schedule·Memory의 전체 고도화나 D-3 종합 판단을 시작하지 않았다.

## S08 판정

기존 FAIL은 **테스트의 payload 계약 불일치**로 분류한다. 제품 adapter는 의도적으로
`state_evidence_dependencies`를 포함한다. 이는 `827a0933a2033c3c6347b4fc71cf2bd8c3f09d10`
State intelligence 제품 커밋에서 도입됐으며, 전달된 상태 원본 참조를 분리하는 계약이다.
반면 `run_recommendation_specialist_tests.py:220`의 기대 집합은 이전 4개 키만 포함한다.
이전 baseline 실패 증거와 현재 코드 경로를 재사용했다. 필드를 제거하거나 Assertion을
바꾸지 않았고 S08을 새 PASS로 세지 않는다. 공통 adapter의 추가 고도화도 하지 않았다.

## 비용과 보존

- 단일 후보 RAM Fixture에서 후보 조회 SQL 30회, 미리보기 29회(반복 동일), DML 0.
  새 API 비용이며 일반 Behavior SQL 3회/캐시 13회와 다른 Fixture다. 지연·속도 개선은 측정하지 않았다.
- 새 LLM·외부 API 호출 없음. 실제 모델·PostgreSQL·Native는 기존 최종 통합 상태를 유지한다.
- 원본 C·D-1·D-2 및 Activity parser REJECT 증거 보존. 새 Activity parser나 자동 Identity 통합 없음.
- 운영 DB·Migration·원격 push·병합·배포 없음.
- C 로컬 종료 유지 / PostgreSQL 동시성 HOLD / Safe Mode 채택 HOLD / Behavior HOLD / Release BLOCKED.
- C 실제 모델 3 NOT_RUN, D-1 N01 원래 FAIL·실제 의미 13 NOT_RUN을 보존한다.
- D-2 추가 개발과 D-3 착수는 보류한다. 실제 모델 환경 재감사나 iPhone 실행은 하지 않았다.
