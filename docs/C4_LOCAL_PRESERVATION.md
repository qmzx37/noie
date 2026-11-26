# C-4 Local Source Preservation

This is a local preservation branch, not a merge, release, or production approval.

## Current Local Adoption Note (2026-11-26)

This document preserves the historical C-4 checkpoint at `95b46170e9cbcf3973f5f8dbfa0825d9dc6ceee3`. Its source-preservation facts and representative Web PASS remain unchanged. The descendant `38c4b3cd3f0f630ba7a3bfdf2d6d113a2613344d` is now approved as the local C development product baseline, including the limited C-3 semantic-preserving server expression policy. See [C_LOCAL_ACCEPTANCE.md](C_LOCAL_ACCEPTANCE.md) and [C_LOCAL_ACCEPTANCE_MATRIX.json](C_LOCAL_ACCEPTANCE_MATRIX.json) for the current policy, evidence, and separate whole-C gates. This note does not adopt Safe Mode globally or approve a release.

## Source Identity

- Base commit: `93bf3b15d042a03823c70a694b4c937225295df8`.
- Branch: `dev/noie-c-four-explicit-daily-20261125`.
- Durable worktree: `C:\Users\qmzx3\noie-worktrees\c4-explicit-daily-20261125`.
- Verified integration source: `C:\Users\qmzx3\AppData\Local\Temp\noie-c-four-local-explicit-number-integration-20261125-1`.
- Source manifest: `C:\Users\qmzx3\AppData\Local\Temp\noie-c-local-server-daily-explicit-number-20261125-1\INTEGRATION.json`.
- Web evidence: `C:\Users\qmzx3\AppData\Local\Temp\noie-c-four-web-daily-gp24-20261125-1\REPORT.txt` and `EVIDENCE.json`.
- Preservation audit: `C:\Users\qmzx3\AppData\Local\Temp\noie-c-four-durable-preservation-20261125-1`.

All 596 manifest source files must match the verified source by raw SHA-256 before and after the local commit. Git stores normalized LF text; the verified Windows source has mostly CRLF plus three inherited LF-only files. Those three unchanged files retain their verified bytes in this worktree after checkout conversion is reconciled; they introduce no Git content diff and are not staged. Committed contents are also checked against the verified source with CRLF-only normalization. This document is the only additional tracked file outside that source manifest.

## Included Changes

- `mobile/App.tsx`: existing chat input handles the explicit server-record list and numbered selection; no added button, menu, or row interaction.
- `mobile/src/noie/localDailyApi.ts`: validates the current account, conversation, source message, displayed response, and performed report; preserves a durable request ID before writes and stores the returned Daily ID locally. No hydration/render-triggered write or automatic write retry.
- `mobile/src/noie/localDailyChatCommand.ts`: `서버에도 기록` lists candidates; `2번 서버에도 기록해줘` explicitly selects. Bare numeric conversation remains ordinary chat. Selection is memory-only and expires on reload.
- `mobile/src/noie/types.ts`, `restoredProposal.ts`, and `mobile/src/features/chat/ChatFeature.tsx`: preserve the already-approved restoration patch. Restored unreferenced assistant content and confirmation cards are withheld in the displayed copy, without replacing the stored original.
- `mobile/tests/restoredUnreferencedResponse.test.cjs`: the existing reusable restoration test from the verified source, not a temporary Web runner or execution artifact.

No backend, Migration, C-3 server-work-order candidate, build alias, browser profile, temporary runner, raw test result, credential, or runtime evidence was imported. Existing tracked files inherited from the base commit are not new evidence introduced by this preservation change.

## Reused Web Result

C-4 representative Expo Web flow: **PASS**, reused from `host-run-2` in the Web evidence directory. No runtime test was repeated for this source-preservation task.

The synthetic user reported `오늘 운동했어.`, saved locally with `남기기`, explicitly selected the record by chat number, and created one server Daily. The existing saved-record screen selected that same Daily. The user then navigated to the existing Dream/GP24 panel and manually reselected the same Daily and correct Goal before approval.

- Daily: `352243cf-e273-4f29-a57d-3839da8f4b7a`.
- Goal: `2bc72ae8-9e5c-4ddb-bd17-69a989e0cb44`.
- Before GP24 approval: progress events zero, links zero.
- After approval: one link and one apply event; quantity `1.000 count` toward `10.000`, displayed `10.0%`.
- Two total progress rows mean configure one plus apply one, not duplicate quantity application.
- User-confirmed report, not externally verified activity or whole-goal completion.

There is no automatic saved-record-to-GP24 target handoff. The representative PASS includes explicit manual reselection across the two existing screens. Model/authentication/extraction were synthetic; product API/domain processing was actual RAM ASGI. PostgreSQL concurrency and iPhone were not tested here. The record-screen contrast issue noted in the Web report remains unchanged.

## Safety and Remaining Decisions

**C-4 whole-completion criteria remain unconfirmed.** The representative Web PASS is not a whole C-4 or A/B/C/D completion declaration.

C-3 adoption was **HOLD at this historical C-4 checkpoint**; the limited local C-3 adoption recorded above supersedes that adoption decision only. PostgreSQL concurrency **HOLD**; Safe Mode adoption **HOLD**; Behavior **HOLD**; Daily overall **PARTIAL**, Native **HOLD**. Existing approved GP24 PASS and Daily HTTP/Web PASS retain only their original scopes.

Frozen7 **NOT_RUN**; N12 **HOLD**; B-7 iPhone **HOLD**; Release **BLOCKED**. iPhone remains in final integration after A-D implementation and local/Web verification. No production deployment.

Original `C:\noie` user changes and the original Temp worktree's four uncommitted changes must remain untouched. This branch preserves the tested source only; it does not change adoption status. No remote push or merge was authorized.

Runtime configuration is not deployment-ready: source API/auth defaults remain unchanged. Any further authorized test must explicitly reuse isolated synthetic authentication and loopback API configuration, not production defaults.
