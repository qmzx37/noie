// Public test configuration shared by Expo and its SDK48 runtime. No secrets.
const TEST_APP_ID = "dev.noie.integration";
const TEST_SLUG = "noie-integration-test";
function invalid() { throw new Error("격리 테스트 설정을 확인해 주세요."); }
function privateHttps(value) {
  if (typeof value !== "string" || !value || value.trim() !== value) return invalid();
  let u; try { u = new URL(value); } catch { return invalid(); }
  const p = u.hostname.split("."), n = p.map(Number);
  const ip = p.length === 4 && p.every(x => /^\d+$/.test(x) && Number(x) <= 255);
  const local = u.hostname === "localhost" || ip && (n[0] === 127 || n[0] === 10 || n[0] === 192 && n[1] === 168 || n[0] === 172 && n[1] >= 16 && n[1] <= 31);
  if (u.protocol !== "https:" || !local || u.username || u.password || u.pathname !== "/" || u.search || u.hash) return invalid();
  return u.origin;
}
function validate(raw) {
  if (!raw || raw.version !== 1) return invalid();
  if (raw.mode === "legacy") return Object.freeze({ version: 1, mode: "legacy", namespace: "" });
  if (raw.mode !== "integration" || !/^[a-z][a-z0-9-]{2,31}$/.test(raw.environmentId || "") || raw.syntheticOnly !== true) return invalid();
  const api = privateHttps(raw.api), auth = privateHttps(raw.auth), daily = privateHttps(raw.daily), gp24 = privateHttps(raw.gp24);
  if (api !== daily || api !== gp24 || new URL(api).hostname !== new URL(auth).hostname || !/^sb_publishable_[A-Za-z0-9_-]+$/.test(raw.publishableKey || "")) return invalid();
  return Object.freeze({ version: 1, mode: "integration", environmentId: raw.environmentId, namespace: `noie_test_${raw.environmentId}_`, api, auth, daily, gp24, publishableKey: raw.publishableKey, syntheticOnly: true });
}
function fromEnvironment(env) {
  if (!env.NOIE_APP_VARIANT || env.NOIE_APP_VARIANT === "legacy") return validate({ version: 1, mode: "legacy" });
  if (env.NOIE_APP_VARIANT !== "integration") return invalid();
  return validate({ version: 1, mode: "integration", environmentId: env.NOIE_TEST_ENV_ID,
    api: env.NOIE_TEST_API_ORIGIN, auth: env.NOIE_TEST_AUTH_ORIGIN, daily: env.NOIE_TEST_DAILY_ORIGIN,
    gp24: env.NOIE_TEST_GP24_ORIGIN, publishableKey: env.NOIE_TEST_AUTH_PUBLISHABLE_KEY,
    syntheticOnly: env.NOIE_TEST_SYNTHETIC_ONLY === "1" });
}
module.exports = { TEST_APP_ID, TEST_SLUG, validate, fromEnvironment, privateHttps };
