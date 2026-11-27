# D-1 Local Acceptance Evidence

2026-11-27 KST. [판정 문서](../../D1_PLACE_LOCAL_ACCEPTANCE.md)와 [계약 대응표](../../D1_PLACE_ACCEPTANCE_MATRIX.json)의 영구 증거다.

이전 Temp 원본은 덮어쓰지 않는다. `SOURCE_MANIFEST.json`의 원본·사본 SHA256으로 바이트 동일성을 확인한다.
이 폴더의 `.gitattributes`는 JSON/TXT의 Git 줄바꿈 정규화를 끈다. 원본과 staged/committed blob도 바이트 동일해야 한다.

| 파일 | 의미 |
| --- | --- |
| `BASE_ACCEPTANCE.json`, `BASE_REPORT.txt` | e4a 단계 20개 그룹 및 수정 전후·기존 계약. |
| `POLITE_ACCEPTANCE.json`, `POLITE_REPORT.txt` | c7 단계 정중형 및 종료된 SQL 책임 분석. |
| `GENERALIZATION_ACCEPTANCE.json`, `GENERALIZATION_REPORT.txt` | f5a 단계 13/17개 그룹, 직접 영향, 원래 모델 입력/기대, 소스 해시. |
| `MODEL_ACCEPTANCE.json`, `LIVE_RESULTS.json` | 기존 실제 모델의 계층별 판정과 N01 원본 FAIL. 분류 13 NOT_RUN과 구분. |
| `RESIDUAL_INITIAL.json` | 이번 4개 국소 계약 첫 실행 3 PASS/1 FAIL 원본. |
| `RESIDUAL_L01_PROBE.json` | provider 검사 전제를 분리한 L01 후속 실행 PASS 원본. |
| `MODEL_INTEGRATION_HANDOFF.json` | C 3건과 D-1 13건을 분리한 통합 이관 및 원본 입력·기대. |
| `EVIDENCE.json` | 이번 실행의 결론·guard·소스 일치·선택 근거. |
| `REPORT.txt` | 이번 수용 판단·실행 및 한계. |
| `SOURCE_MANIFEST.json` | 복사한 원본 경로와 바이트 해시, 미복사 대용량 모델 로그의 원본 해시. |

과거 문서의 PARTIAL/다음 작업은 당시 기준을 보존한 이력이다. 최신 사용자의 모델 환경 이관 승인에 따른 **현재 bounded 로컬 수용 판정**은 상위 판정 문서와 대응표를 따른다. 과거 FAIL을 소급 PASS로 변경하지 않는다.
합성 계정·RAM 데이터만 포함한다. 원본 모델 prompt 대용량 dump, 운영 비밀, 모델 파일, 임시 bridge 및 실행기를 저장소에 복사하지 않는다.
제품 결함 미재현으로 제품 수정 없음. 실제 모델/SQL 재감사, C 반복 검증, D-2/D-3 개발, push/merge/deploy 없음.
