# Place 심화 2차 인계

## 기준과 판정

- 승인 기준: `88de2ff2d5aa82bffd868336c9cf3c1f01464b11`.
- 서버 소유 확인 표현 제품: `eacf628f66d68a0f7ad0a96e11ef8fcc9221c9fd`.
- 현재 발화 우선 최종 제품: `990a18bc4d8828e5f8de0bd8b21ae699c82b325b`.
- Worktree: `C:\Users\qmzx3\noie-worktrees\d1-place-experience-20261127`.
- Branch: `dev/noie-d1-place-experience-20261127`.
- Place 심화는 **PARTIAL**. 원래 E02 문자열 Assertion은 FAIL로 보존한다.
- 실제 모델은 NOT_RUN. 이번 RAM/ASGI와 fake SDK 출력은 실제 모델 지능 PASS가 아니다.

## 1. E02와 서버 소유 표현

기존 자유 질문은 공통 Suggest Guard에서 계속 보류된다. Guard의 문장 허용 목록이나
자유문장 판별기를 수정하지 않았다. 차단된 문장에서 행동을 추출하여 재게시하지 않는다.

새 `PlaceQuestion`은 현재 목적(reading/study/rest)과 이미 전달된 선호·선택적 경험의
opaque evidence ref만 선택한다. 모델이 공개 문구·완료 효과·객관적 장소 특성·이유를
작성하는 필드는 없다. 원문 구간 검증을 통과한 보고, 해당 목적과의 일치, 현재 소유자와
사용 권한, 현재 snapshot이 확인될 때 서버가 출처 귀속 설명과 질문을 구성한다.

대표 실제 응답:

> 독서 장소를 고를 때, 직접 보고하신 선호 "나는 독서할 때 조용한 카페를 좋아해."와 경험
> "나는 독서할 때 큰카페에서 사람이 많아 불편한 경험을 겪었어."를 참고했어요. 과거 보고가
> 현재 장소의 상태를 증명하지는 않아요. 지금도 이 선호를 적용하고 현재 조건을 확인한 뒤 고를까요?

이는 일반 fallback이 아니다. 사용자 자신의 선호·불편 이유·목적이 최종 응답에 보존된다.
다만 특정 장소를 선정한 추천, 객관적인 현재 혼잡도 판단, 실제 모델의 추론 품질 PASS는 아니다.
원래 E02 기대 문구 `현재 조용한 장소인지 확인한 뒤 고를까요?`와 다르므로 기존 문자열
FAIL은 유지하며, 새 표현의 의미 보존 검증을 별도로 기록한다. 채택에는 이 차이를 인정하는
수용 판단이 필요하다. 기존 Assertion을 변경하지 않았다.

확인 질문은 NEEDS_INPUT이며 Recommendation·Action·Daily·Goal Progress를 만들지 않는다.
기존 assistant/ChatRequest 완료 transaction에서 입력·응답·Place 출처 snapshot의 영수증을
묶는다. 재전송과 서버 복원 조회는 현재 근거를 다시 확인한다. 일반 응답에는 이 기능의
추가 출처 조회를 하지 않는다. 기존 DB 모델·Migration·독립 API·모바일 변경은 없다.

### 증거

원본 디렉터리 접두사는 `%TEMP%\noie-d1-place-deepening2-20261127-`이다.

| 계약 | 최종 결과 | 근거 실행 | 의미 |
|---|---|---|---|
| S01 | PASS | 19-current-after | 원래 E02 입력, 이유·선호·목적 최종 표시. 원래 문자열 비교는 별도 FAIL |
| S02 | PASS | 10-write-audit | 동일 요청 재사용, 원문 변경 후 409, 추가 모델 호출·새 Action 없음 |
| S03 | PASS | 1-initial | 잘못된 목적 및 자기 선언 필드 거부 |
| S04 | PASS | 1-initial | 휴식 목적의 직접 선호 표시 |
| S05 | PASS | 6-restriction | 영수증 제거 후 재전송 409·복원 restricted |
| S06 | PASS | 6-restriction | 실제 adapter/parser + fake responses.create 1회, 구조화 schema 확인 |
| S07 | PASS | 4-recovery-impact | 실제 완료 commit 후 응답 유실 주입, 같은 응답 재사용·중복 없음 |
| S08 | FAIL | 4-recovery-impact | 기존 adapter 하위 4검사 중 payload 키 기대값 1건 불일치 |
| S09 | PASS | 10-write-audit | 기존 Memory 사용제한 적용 뒤 질문 재사용 409·새 Action 없음 |
| S10 | PASS | 19-current-after | 현재 직접 선호/부정 보고가 있으면 과거 선호 재확인 후보 거부 |
| R01 | PASS | 9-daily-withdraw | 기존 Daily 명시 승인 철회 뒤 Place 근거·질문 캐시 거부 |
| R02 | PASS | 17-final-guard | REJECT된 후보 없이 최종 원래 Activity의 타인 수행 거부 |

S08은 baseline에서도 같은 실패였다(5-adapter-baseline). baseline adapter blob과
88de2ff의 adapter blob은 둘 다 `182683e44b851548fead19efcbaa517815237f5b`이다.
기존 검사에는 이미 존재하던 `state_evidence_dependencies` 키가 기대 집합에 빠져 있다.
원래 검사를 수정하지 않았고, 이 실패를 제품 퇴행이나 새 PASS로 바꾸지 않는다.
그 그룹의 다른 3개 하위 검사는 통과했다. 그룹 전체는 FAIL이다.

S02 최초 관측은 안전 차단 403으로 Assertion FAIL이었다. Place 출처 불일치를
재사용 거부 ValueError로 전달하도록 좁게 수정하여 동일 계약에서 409 PASS했다.
최초 실패 증거는 1-initial에 보존한다.

직접 영향 E03/E08/E09/E10은 7-impact에서 PASS했다. 기존 10 PASS·8 PASS 등을 새 수치에
다시 합산하지 않는다. 최종 고유 S/R 계약은 **11 PASS / 1 FAIL**이며 한 번의 통합 실행은 아니다.
기존 E02는 4-recovery-impact에서도 FAIL이다.

S10은 새 표현 후보에서 재현된 실제 결함이다. 현재 발화의 dislike가 있는데도 과거 like를
지금도 적용할지 물었다(18-current-before FAIL). 기존 current_preference_report를 재사용하여
이 경우 역사적 선호 질문을 거부했고, 부정형 현재 보고도 임의로 반대 선호로 만들지 않고
현재 근거로 우선한다. 동일 첫 입력과 추가 직접 부정 입력은 19-current-after PASS했다.
이는 안전한 거부이며 새 개인화 추천 품질 PASS로 계산하지 않는다. E03/E08 영향 회귀도 통과했다.

## 2. 장소 동일성·별칭: HOLD

Object의 최초 `kind=place` Identity 생성 계약은 존재한다. 그러나
`ActivityObjectReferenceRequest.activity_id`와 검증된 Activity 원문 구간이 선행 조건이다.
`PlaceEvent`를 이 입력으로 받는 계약이나 PlaceEvent→Identity 승인 연결은 없다.

8-identity-before의 실제 /chat 입력 `카페에서 독서했어.`는 PlaceEvent를 만들었고,
동일 Message의 기존 Daily API 실행은 completed 및 Daily 1건을 반환했다.
그러나 Activity는 0건이어서 Mention 선택 전에 전제 Assertion이 실패했다.
Object 승인·Identity 연결·별칭 변경은 이 실행에서 **NOT_RUN**이다. 이를 모든 Place 입력의
불가능성이나 Object 소유권 실패로 일반화하지 않는다. 테스트 전제 실패/진입 공백이다.
`IDENTITY_PROBE.py`와 원래 FAIL을 실행 폴더에 보존했다. 이후에 도달하지 못한 가상 DTO
Assertion은 현재 제품 계약이나 검증 결과가 아니며 제품에 반영하지 않았다.

장소 조사구를 분리하는 후보를 두 단계로 시험했다. 해당 후보에서는 실제 API 최초 선택,
서로 다른 동일 label의 Identity 보존, 직접 영향 검사도 통과했으나, 복합 주어 반례
`저는 친구가카페에서 독서했어요.`를 사용자 수행으로 잘못 만들었다(16-nested-subject).
정규식/주어 예외를 계속 추가하지 않고 이 후보를 **REJECT**했다. 원래 Activity/Place parser
제품 파일로 되돌렸으며 기존 사용자 변경은 없었다. 후보 diff와 검증 코드를 같은 실행 폴더의
`REJECTED_LOCATIVE.diff`, `IDENTITY_CANDIDATE_TESTS.py`에 보존한다.
11~15 실행의 후보 PASS를 현재 제품 PASS로 집계하지 않는다.
17-final-guard의 R02는 최종 원래 Activity 소스에서 두 타인 주어 반례의 Activity 0건을 확인했다.
따라서 최종 제품에서 최초 연결 공백은 여전히 HOLD이며 새 자동 연결/별칭 기능은 없다.

관련 경계:

- `agent/object_reference_service.py`: Activity 소유권과 Activity evidence 내부 source_span 검증.
- `agent/object_identity_service.py`: 최초 승인 생성은 mention에 결속. non-Thing revision은 1만 허용.
- `agent/thing_management_service.py`: alias/link 연산은 kind=thing 전용.
- `agent/thing_effective_service.py`: correct_link/replay 코드도 Thing 계층에 한정.

따라서 기존 Thing의 correction 코드가 없다고 단정하지 않는다. Place에 그대로 사용할 수
없다는 점이 의존성이다. 이름으로 자동 연결하거나 Thing 검사를 완화하지 않았다.

필요한 최소 선행 계약은 **PlaceEvent/Message의 정확한 대상 구간을 원천으로 삼는 명시적
Identity 선택과 그 승인·revision·영수증 계약**이다. 새 저장 구조를 먼저 만들지 않고
기존 Action 영수증으로 충분한지 결정해야 한다. 여러 후보·별칭·다른 지점·이전 대화·
cross-Identity 정정의 현재 제품 PASS는 주장하지 않는다. D-2 전체 개발을 재개하지 않았다.

## 3. 영속 Place 정정: 전용 기능 HOLD / 기존 원문 철회 연결 PASS

`models/place_event.py`에는 source/metadata/timestamps가 있으나 승인된 Place revision,
정정 종류, supersedes/status 또는 effective identity 연결 계약이 없다.
`updated_at`을 임의 revision으로 취급하거나 metadata JSON을 무계약 정정 저장소로 쓰지 않았다.

R01은 실제 기존 Daily API로 다음을 확인했다.

1. 같은 Place 선호 원문을 사용자가 명시적으로 Daily에 기록한다.
2. 장소 개인화 확인 응답을 만든다.
3. Daily withdraw Action의 승인 전 execute는 409, 기존 revision은 유지된다.
4. preview_digest를 확인하여 명시 confirm/execute한다.
5. 기존 `unchanged_source`/`source_views` 정책으로 이전 Place가 후속 context에서 제외된다.
6. 같은 개인화 질문 요청은 409이며 모델 재실행은 없다.
7. 기존 PlaceEvent 1행과 Message 원문은 보존된다. Daily는 명시 생성한 1행, Goal Progress는 0건이다.

이는 기존 Daily 원문 철회가 Place 후속 활용을 차단함을 검증한 것이며 새 Place 정정 기능이 아니다.
독립 Place 기록의 잘못된 장소/평가 재귀속, 실제 선호 변화, 과거 사실 철회는 서로 다른 연산으로
승인 대상·현재 revision·대체 보고/연결·기존 유효 이력의 처리·재전송 영수증을 정해야 한다.
이번에는 원문이나 기존 경험 행을 덮어쓰거나 삭제하지 않았다.

## 협력·비용·보호 상태

- Place→Recommendation/Lv4는 출처 귀속 확인 응답까지 검증했다.
- Memory 목적 제한, Daily의 기존 명시 승인 철회와 후속 Place 배제를 검증했다.
- State·Schedule·Object 전체 기능을 추가하지 않았다. 종합 판단과 실제 모델 품질은 최종 통합/D-3 별도 범위다.
- 실제 모델 호출·외부 API·신규 서비스 0. fake adapter 경계는 1회 호출을 확인했다.
- Place 질문의 발행·캐시 검증은 현재 근거를 추가 조회한다. 일반 응답 분기는 별도 Place 조회 없이 즉시 반환한다.
- 이번에는 지연 및 SQL 총량을 별도 측정하지 않았으며 전차의 21→22회 수치를 새 경로 수치로 재사용하지 않는다.
- 후보의 Activity/Place parser 파일은 최종 HEAD와 기준 88de2ff의 blob 일치를 확인한다.
- C 로컬 종료, 기존 D-1 bounded 종료 및 증거 보존.
- C 실제 모델 3 NOT_RUN, D-1 N01 원래 FAIL/실제 의미 13 NOT_RUN 이관 유지.
- PostgreSQL 동시성 HOLD / Safe Mode 채택 HOLD / Behavior HOLD / Release BLOCKED.
- D-2 추가 개발·D-3 착수·운영 연결·Migration·push·병합·배포 없음.

최우선 다음 작업은 PlaceEvent를 직접 원천으로 삼는 명시적 연결·정정 계약의 승인이다.
이번 서버 소유 표현의 새 의미 보존 결과와 원래 E02 문자열 FAIL의 수용 여부도 구분해 결정한다.
