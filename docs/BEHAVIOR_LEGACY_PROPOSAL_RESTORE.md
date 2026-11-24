# 원문 ID 없는 구버전 제안 복원 정책

## 승인된 범위

기준 `35c67d14b7c177ec6b989dc13228771440156515`에서 이어지는 화면 전용 변경이다.
복원된 assistant 중 원문 messageId가 없고 `readProposalView`로 검증되는 제안 표시가 있는
경우에만 첫 화면부터 다음 안내를 표시한다.

> 이전 제안의 출처를 확인할 수 없어 표시를 보류했어요.

원문 ID의 빈 문자열/공백도 식별자 부재로 처리한다. 문자열 ID가 있으면 기존 서버 확인
경로를 유지한다. 유효한 marker가 없는 일반 대화/수행 보고/과거 대화는 이번 정책으로
추가 차단하지 않으며, 새로 받은 응답에도 이 복원 정책을 적용하지 않는다.

## 구현

- `restoredProposal.ts/legacyProposalKey`: 세션·로컬 메시지 ID로 복원 당시의 표시 대상만
  기록한다. 서버 출처 추정 키가 아니며 본문·시각·순서는 사용하지 않는다.
- `restoredProposalKeys`: 기존 loadSavedData가 세션을 화면에 넣기 전에 계산하는 Set에
  legacy 표시 키를 포함한다. 새로 받은 메시지는 이 복원 스냅샷에 등록되지 않는다.
- `projectRestoredSession`: 대상에만 `proposalDisplay=legacy_unbound`를 화면 투영한다.
  원본 text/reply/analysis/시각/순서 및 저장 JSON을 바꾸거나 삭제하지 않는다.
- `ChatFeature.tsx/ChatBubble`: 기존 조기 안내 분기를 재사용해 본문/상세/카드를 표시하지 않는다.
- `types.ts`: 화면 전용 상태 하나를 추가한다. 서버 DTO/DB/승인 상태 변경이 아니다.

`readRestoredProposals`는 실제 source 키만 조회하므로 legacy 키는 GET을 발생시키지 않는다.
App은 계속 원본 sessions를 저장하고 visibleChatSession만 렌더링한다. Backend/Guard/
Action/Receipt/Daily/Goal/Safe Mode는 수정하지 않는다.

## 검증과 보존

외부 자료: `C:\Users\qmzx3\AppData\Local\Temp\noie-c-behavior-legacy-proposal-restore-20261124-1`.
기존 FORMAT_EVIDENCE에 해시가 고정된 실제 ID 없는 COMP01 생성식/응답과 기존 SM08 짧은
제안 응답을 재사용한다. 짧은 제안은 같은 legacy 생성식에 넣은 명시적인 파생 통제자료다.
실제 사용자 기기 캐시를 수집한 자료는 아니다.

선택한 클라이언트 계약:
- L01/L02: 원본 COMP01/동일 marker의 정상 짧은 제안 안내만 표시, 조회·실행·저장 delta 0.
- L03: marker/ID 없는 일반 대화·수행 보고·과거 대화 유지.
- L04: 새 응답은 같은 본문/시각/marker라도 복원 대상에서 제외.
- L05/L06: 유효하지 않은 marker 제외, 누락/빈/공백 원문 ID 처리.
- L07: 반복 투영 후 원본 JSON/시각/순서 보존, 세션 범위 분리.
- L08: 유효 marker와 원문 ID가 함께 있는 변형에서도 기존 서버의 제한/허용 판정 유지.
- 복원 client C01/C02/C03: 기존 ID 있는 제한/허용 Suggest 및 일반 응답 서버 판정 유지.
  이 이름은 Held-out 수행 보고 C01~C08과 다른 계약이다. 해당 통합 회귀는 실행하지 않는다.

선택 실행은 기존 `restoredProposal.test.cjs`에 `NOIE_RESTORE_CASES`로 정확한 ID를 전달한다.
미지정 ID는 실패시키고, 기존 결과 파일을 덮어쓰지 않는다. 기존 fixture/format SHA256과
격리 출력 환경은 markerless 복원 문서와 동일하다.

원본 COMP01 FAIL 및 이번 수정 전/후 결과를 모두 보존한다. 이 부분 정책은 승인된
구현 범위에서만 수용하며, Safe Mode 채택 HOLD/Behavior HOLD/Release BLOCKED를 유지한다.
ID도 marker도 없는 과거 메시지의 일반적 사실 안전성은 해결하지 않았다.
실제 React 전체 mount/HTTP 서버/브라우저/PostgreSQL/iPhone/모델 호출/배포는 실행하지 않는다.
