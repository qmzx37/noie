# Offline Authentication Fix: SDK48 Port

Product baseline: `fb817e448ad6f8135187dbc21d76f78c1b1c0e31`.
Product fix: `e96826d473919fcc254b499d97d3d8a68068d64d`.
Verified test-copy fix: `7e1336e972d8c94a4d46c4f76183fa56c2ce074b`.
Device evidence: `84ed52dd4c2e05c9e7c470f3d4ae2cd08badb2e9` in the
independent SDK58 history repository. No branch was merged.

## Product Scope

Only `supabaseAuth.ts`, `chatAuthFetch.ts` and their existing auth tests changed.
Transport failure and HTTP 408/429/5xx preserve refresh credentials while denying
the current operation. Expired access tokens do not become valid credentials.
Explicit 400/401/403 rejection, malformed token responses, storage failure and
logout/account-generation fences retain their fail-closed behavior.

No SDK58 dependency, Expo configuration, entry point, test issuer, TLS assets,
firewall controller or integration environment was imported into product code.
The SDK48 package manifests, lockfile, UI and backend remain unchanged.

## Checks And Evidence

- SDK48 auth, H12 transition, integration-boundary and account-storage regression:
  128 PASS / 0 FAIL, including the seven focused OFFAUTH cases (not additive).
- TypeScript 4.9.5: PASS, using existing packages matching the SDK48 lockfile.
  No download/install; the temporary dependency junction was removed.
- `git diff --check`: PASS. Committed sources match the verified auth fix after
  CRLF/LF normalization; hashes and commands are in `PORT_PROVENANCE.json`.
- `DEVICE_EVIDENCE.json` preserves the exact sanitized historical snapshot,
  including original FAIL/HOLD/NOT_RUN and bounded device results. It contains
  neither the SQLite database nor passwords, private keys or raw tokens.

The reused phone PASS is Expo Go SDK58 on iPhone 13 Pro with a fixed IP and
temporary HTTPS-only block: retained chat on failed refresh, same-issuer recovery
without password login, one user/request/assistant, no persisted pending replay.
Natural Wi-Fi/IP-change recovery remains HOLD. Raw Keychain and grant bodies were
not inspected. No new SDK48 device run was performed or implied.

## Shutdown

`CLEANUP.json` records actual process/rule/secret cleanup and separately identifies
user-attested iPhone logout and test CA removal. Existing account/chat data,
the synthetic SQLite, global Expo account and other user settings are preserved.
Public test certificates and source archives are evidence, not active trust.

New paid API calls: 0; cost: USD 0. Existing HOLDs and Release BLOCKED remain.
