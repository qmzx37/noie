import Constants from "expo-constants";

type Environment = { version: number; mode: "legacy" | "integration"; namespace: string;
  environmentId?: string; api?: string; auth?: string; daily?: string; gp24?: string; publishableKey?: string };
const { validate, TEST_APP_ID, TEST_SLUG } = require("../../integrationConfig");
const manifest = Constants.expoConfig;
export const runtimeEnvironment: Environment = validate(manifest?.extra?.noieEnvironment);
if (runtimeEnvironment.mode === "integration" && (manifest?.slug !== TEST_SLUG || manifest?.scheme !== TEST_SLUG || manifest?.ios?.bundleIdentifier !== TEST_APP_ID)) {
  throw new Error("격리 테스트 앱을 확인해 주세요.");
}
if (runtimeEnvironment.mode === "legacy" && manifest?.slug !== "noie-emotion-analyzer") throw new Error("앱 환경을 확인해 주세요.");
export function environmentEndpoint(name: "api" | "auth" | "daily" | "gp24", legacy: string | undefined) {
  return runtimeEnvironment.mode === "integration" ? runtimeEnvironment[name]! : legacy;
}
export function environmentKey(key: string) { return runtimeEnvironment.namespace + key; }
export const secureKeychainService = runtimeEnvironment.mode === "integration" ? `noie.integration.${runtimeEnvironment.environmentId}.refresh` : "noie.auth.refresh";
export function requireLegacySocialLogin() {
  if (runtimeEnvironment.mode !== "legacy") throw new Error("격리 테스트에서는 테스트 계정 로그인을 사용해 주세요.");
}

// Readiness is configuration evidence, never authentication or execution authority.
// No cross-request cache: every request checks the server again.
export async function environmentFetch(input: string, init?: RequestInit): Promise<Response> {
  if (runtimeEnvironment.mode === "legacy") return fetch(input, init);
  let target: URL;
  try { target = new URL(input); } catch { throw new Error("격리 테스트 주소를 확인해 주세요."); }
  if (![runtimeEnvironment.api, runtimeEnvironment.auth].includes(target.origin) || target.username || target.password || target.hash) {
    throw new Error("격리 테스트 외부 연결이 차단됐습니다.");
  }
  const controller = new AbortController(), timer = setTimeout(() => controller.abort(), 5000);
  try {
    const readyUrl = runtimeEnvironment.api + "/integration-test/ready";
    const ready = await fetch(readyUrl, { redirect: "error", cache: "no-store", signal: controller.signal });
    if (!ready.ok || ready.url !== readyUrl) throw new Error("not ready");
    const value = await ready.json();
    if (value.version !== "noie-integration-v1" || value.environment_id !== runtimeEnvironment.environmentId || value.auth_origin !== runtimeEnvironment.auth || value.model_calls !== "blocked" || value.database !== "isolated_sqlite" || value.synthetic_only !== true) throw new Error("wrong environment");
  } catch { throw new Error("격리 테스트 서버의 준비 상태를 확인할 수 없습니다."); }
  finally { clearTimeout(timer); }
  if (init?.signal?.aborted) throw new Error("요청이 취소됐습니다.");
  const response = await fetch(input, { ...init, redirect: "error" });
  if (!response.url || new URL(response.url).origin !== target.origin) throw new Error("격리 테스트 연결 변경이 차단됐습니다.");
  return response;
}
