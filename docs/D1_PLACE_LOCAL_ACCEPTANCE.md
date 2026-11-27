# D-1 Place Local Acceptance

## Decision

2026-11-27 KST. 사용자가 채택한 제품 기준은 `f5a2416f46c0499b741aed1f5b7cdbd4373d1e0a`다.
이번 확인에서 추가 필수 제품 결함은 재현되지 않았다. **확인된 bounded Place의 로컬 개발·RAM/ASGI 수용 범위는 PASS이며 종료 가능하다.** 실제 모델·최종 통합까지 포함하는 D-1 전체 PASS를 뜻하지 않는다.

- Worktree: `C:\Users\qmzx3\noie-worktrees\d1-place-20261126`.
- Branch: `dev/noie-d1-place-20261126`.
- 이번 검증 코드 커밋: `795ed04e567c77811aefbf0624e4c56e5cb32baa`.
- 이번 제품 코드 변경: 없음. 현재 제품은 위 `f5a2416...`와 동일하다.
- 수용표: [D1_PLACE_ACCEPTANCE_MATRIX.json](D1_PLACE_ACCEPTANCE_MATRIX.json).
- 영구 증거: [증거 목록 및 원본](evidence/d1-local-acceptance-20261127/README.md).
- 이 문서의 인계 커밋은 Git 이력에서 식별한다. 제품·검증·인계 커밋을 구분한다.

## Contract and Responsibility

근거는 [Place v0.1](../backend/PLACE_V1.md), [Lv3 기준](LV3_BASELINE.md), [Lv4 명세](LV4_SPEC.md)의 Place/context/provider 계약이다.
PlaceEvent는 사용자 원문에 근거한 **틀릴 수 있는 해석**이다. GPS, 실제 센서 방문 증명, 정규화된 장소 Identity가 아니다.
과거 방문·현재 장소·like/dislike는 다른 의미이며 미래 계획·질문·타인 경험·Memory만으로 채운 지시어를 방문 사실로 만들지 않는다.

현재 경로는 `/chat`의 user Message 저장 → Orchestrator typed 결과 → Gateway → Action → Executor → PlaceEvent다.
후속 문맥은 현재 장소 resolver → Recommendation/Lv4 provider → Evidence/SourceBinding 재검증으로 전달된다.
Message 원문, 소유권, 출처 목적 제한, Action attempt 및 중복 방지 정책은 그대로다.

| 경계 | 제품 위치 | 확인한 책임 |
| --- | --- | --- |
| 원문 절 해석 | `backend/agent/place_report.py::parse_place_report` | 시점·대상·서술·부정·대조 분리. affirmative/current만 context로 투영. |
| 현재 장소 | `place_event_service.py::resolve_current_situation` | 명시 보고 시각, 현재 소유자, 정확한 PlaceEvent/완료 Action, 120분 만료, pending/departed/ambiguity 처리. |
| 기록 | `record_place_event_executor.py::record_place_event_executor` | 활성 소유자·원문·대화·attempt 검증, 파싱 가능한 frame과 후보의 부정/미래/대상 충돌 거부, 짧은 commit 및 기존 UNIQUE 재사용. |
| 추천 읽기 | `recommendation_context.py::load_recommendation_context`, `lv4/read_providers.py::make_read_providers` | 추천 의도·관련성 확인 후 현재 장소 및 별도 선호를 최소 전달. |
| 근거 검증 | `lv4/read_providers.py::read_evidence_links`, `chat_recommendation_binding.py::_source_snapshot` | 원문·사용자·정확한 기록·사용 목적·현재성 재확인. VERIFIED_SOURCE는 의미 진실성 인증이 아니다. |

PLACE_V1의 '인증이 없다'는 과거 설명은 현재 인증 라우터와 다르다. 현재 소유권 검증의 실행 근거는 기존 T07이다.
독립 Specialist, 전용 모바일 UI, Object Identity 통합, 새 정정/철회 API, Schedule Place ID 연결은 확인된 필수 D-1 계약이 아니다. 이번 종료 조건에 추가하지 않는다.

## Reused Evidence

아래는 서로 다른 실행 및 중복되는 그룹이다. 전부를 더해 고유 PASS 수나 단일 통합 PASS로 표현하지 않는다.

| 제품 단계 | 기존 결과 | 사용 범위 |
| --- | --- | --- |
| `e4a7c733...` | 12 PASS/8 FAIL → 20 PASS | 저장·조회·재전송, 이동/이탈/만료/pending, 선호 구분, 소유권, SourceBinding, Recommendation 전달. |
| `c7c231717...` | 국소 7 PASS, 영향 10 PASS | 정중형 처리 및 조회 책임 분석. 이전 PE05의 제한 결과는 당시 기준으로 보존. |
| `f5a2416...` | 신규 13건 1 PASS/12 FAIL → 13 PASS; 최종 국소 17 PASS | 시점·대상·서술·부정·전환의 bounded clause 처리와 원문 검증. |
| `f5a2416...` 영향 | 10 PASS, 5 PASS, 이관 PE05 1 PASS | 직접 영향만 확인. final-impact 5건은 10건과 겹치므로 별도 고유 건수로 더하지 않음. |

신규 후보의 P06/P07/P08 수정 전 실패와 수정 후 성공은 generalization 원본 증거에 남아 있다.
PE05는 사용자 승인에 따라 미지원 pending 기대에서 current 보고를 요구하는 더 강한 계약으로 이관됐으며, 과거 결과를 덮지 않았다.

## Limited Residual Checks

기존 증거에서 직접 조합 확인이 부족한 4개 그룹만 실행했다. 기존 전체 20개, 모델 13개, SQL 감사, C 회귀를 반복하지 않았다.
모두 실제 `main.app` RAM·ASGI `/chat` 및 실제 Action/Executor/PlaceEvent 경로다. Orchestrator·분석·기본 답변은 합성 callback이며 실제 모델 품질 검증이 아니다.

| ID | 실제 입력/확인 | 관측 |
| --- | --- | --- |
| L01 | `어제 작업실에 있었어. 아까 카페에 있었어. 현재 도서관에 있어.` | context 도서관 1행, 정확한 user_message_id, 현재 도서관. 지원 선택 질문에서 legacy/Lv4 모두 도서관만 전달. |
| L02 | 연구실 보고 후 `어제 도서관에 있었어. 내일 카페에 있을 거야.` | visit 도서관만 추가. 현재 연구실 유지, 미래 카페 행 없음, 시각/선호 미추정. |
| L03 | 도서관 보고 후 지시어·후속 질문·가정·타인·인용 5발화 | 새로운 PlaceEvent 0, 이전 정확한 원문/기록/보고 시각 유지. 지시어를 새 장소 보고로 추론하지 않음. |
| L04 | 도서관 현재 보고 후 `카페는 좋아.` | preference/like 카페만 추가. 현재 도서관 유지, provider에서도 두 의미 분리. |

이 4개는 **두 실행의 결과**다. 첫 실행 L02/L03/L04 PASS, L01 FAIL; 후속 L01 단독 확인 PASS다. 4건 단일 실행 전부 PASS라고 하지 않는다.
L01 첫 FAIL은 provider 검사 질문 `작업실 카페 도서관 중 어디에 있을까?`가 기존 `recommendation_needed`의 추천 요청 범위에 들지 않는다는 검사 전제 오류였다.
원문·저장 결과·resolver는 정상이고 provider diagnostic은 skipped였다. 원래 FAIL은 `RESIDUAL_INITIAL.json`에 보존한다.
최종 검사는 해당 질문에서 빈 context를 확인하고, 기존 지원 질문 `카페 갈까 도서관 갈까?`에서 도서관만 전달되는지 추가 확인했다.
제품 의도 판별이나 Guard를 바꾸지 않았다. 미지원 질문을 이해했다고 PASS 처리하지 않는다.

Recommendation/DailyLifeEvent/GoalProgressEvent 신규 쓰기는 4그룹 모두 0이다. 필요한 Place 기록 Action과 `/chat` Message는 정상 생성된다.
읽기 provider의 전체 DB fingerprint 전후 동일, DML 0을 확인했다. 이는 SQLite RAM 관측이며 독립 PostgreSQL 잠금/동시성 증거가 아니다.

## Actual Model Integration Transfer

기존 실제 관측을 [MODEL_ACCEPTANCE.json](evidence/d1-local-acceptance-20261127/MODEL_ACCEPTANCE.json)에 원본 바이트로 보존했다.

- 기존 LLaMA GGUF 존재·정상 로드 및 loopback JSON smoke: PASS.
- native `/v1/responses`: 404. 전체 제품 입력 9,201 tokens > effective slot 8,192: upstream 400.
- 실제 제품 N01 저장 기대: **FAIL**, Place 0/기대 1. 채팅 HTTP 200은 장소 저장 성공이 아니다.
- 의미 분류에 도달하지 않았으므로 N01을 포함한 D-1 실제 자연어 13건: **NOT_RUN**.
- 추가 일반화·이동 후속 문맥·Recommendation의 실제 모델 의미 검증: **NOT_RUN**.
- **C의 실제 모델 3 NOT_RUN**은 별도 인계이며 D-1의 13건과 합산하지 않는다.

이는 Place Agent의 자연어 오분류 증거가 아니다. 공통 최종 통합 과제로 전체 원본 prompt/schema와 출력 여유를 수용하는 승인된 endpoint를 확보한 뒤 원래 입력·기대값으로 실행한다.
이번에는 모델 연결 감사를 반복하거나 공통 adapter, prompt, schema, 모델 metadata를 변경하지 않았다. 새 다운로드·유료 API·운영 자격증명 사용도 없다.

## Cost, Limits and Remaining Work

SQL 구조는 사용자 승인대로 유지한다. 기존 PC01의 별도 6 ORM session/서로 다른 기준 시각 및 전체 SQL 200→200은 기존 Fixture 한 표본의 결과이며 이번 재측정이 아니다. 일반 Behavior의 3회/캐시 13회와 다른 Fixture이므로 직접 비교하지 않는다.
추가 제품 DB·LLM 호출은 없다(제품 변경 없음). 이번 provider 관측 SQL은 부록 증거에 기록했으며 지연 개선이나 SQL 최적화를 주장하지 않는다.

- 확인된 로컬 범위에서 반드시 고쳐야 할 추가 제품 결함: 이번 제한 검증에서는 재현되지 않음.
- 자유 한국어 전체 지원은 미입증. parser 최대 4절/대상 60자, 현재 후보 26개, 문맥 120분 등의 제한 유지.
- 복잡한 수식·비유·오탈자·임의 접속 구문, 미지원 추천 의도와 별칭 추론은 자동 지원으로 선언하지 않는다.
- resolver는 미확정 현재 상태를 보류한다. 그러나 모든 미파싱 발화를 모든 PlaceEvent 기록 경계에서 일괄 거부하는 설계는 아니다. 기존 해석 계약과 모델 품질 의존이 남는다. 올바른 typed 결과 재생만으로 모든 잘못된 모델 후보의 저장 불가를 입증하지 않는다.
- background는 durable queue가 아니며 Action 단위 중복 방지가 전체 pipeline exactly-once 보장은 아니다. 기존 한계를 새 D-1 필수 기능으로 확장하지 않는다.
- 제품·모바일·Migration은 미변경. iPhone, 독립 PostgreSQL, 전체 실모델/운영 통합은 이번 NOT_RUN/HOLD이며 로컬 PASS로 승격하지 않는다.

최우선 후속 한 건은 **공통 최종 통합에서 호환 endpoint를 확보하고 원래 D-1 13개 의미 계약을 실행**하는 것이다. D-2/D-3 개발은 별도 승인 전까지 시작하지 않는다.
C 로컬 종료, C 문자열 3 FAIL/의미 보존 3 PASS 및 실제 모델 3 NOT_RUN을 보존한다.
PostgreSQL 동시성 HOLD / Safe Mode 전체 채택 HOLD / Behavior HOLD / Release BLOCKED 유지. 원격 push·병합·배포·운영 Migration 없음.
