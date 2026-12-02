const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const ts = require('typescript');
const config = require('../integrationConfig');
const root = path.resolve(__dirname, '..');
const raw = () => ({ version: 1, mode: 'integration', environmentId: 'iphone-test',
  api: 'https://192.168.1.20:8443', auth: 'https://192.168.1.20:8444',
  daily: 'https://192.168.1.20:8443', gp24: 'https://192.168.1.20:8443',
  publishableKey: 'sb_publishable_SYNTHETIC', syntheticOnly: true });
const marker = () => ({ version: 'noie-integration-v1', environment_id: 'iphone-test',
  auth_origin: raw().auth, model_calls: 'blocked', database: 'isolated_sqlite', synthetic_only: true });
function harness({ environment = raw(), changeManifest = () => {}, ready = marker(), failReady = false, redirect = false } = {}) {
  const manifest = { slug: config.TEST_SLUG, scheme: config.TEST_SLUG,
    ios: { bundleIdentifier: config.TEST_APP_ID }, extra: { noieEnvironment: environment } };
  changeManifest(manifest);
  const data = new Map([['noie_auth_session_v1', 'PRODUCTION_UNTOUCHED'], ['noie_sessions_v1', 'PRODUCTION_UNTOUCHED']]);
  const secure = new Map([['noie.auth.refresh:noie_auth_refresh_v1', 'PRODUCTION_UNTOUCHED']]);
  const calls = [], modules = new Map();
  const storage = { getItem: async k => data.get(k) ?? null, setItem: async (k,v) => data.set(k,v), removeItem: async k => data.delete(k) };
  function load(relative) {
    const file = path.resolve(root, relative);
    if (modules.has(file)) return modules.get(file).exports;
    const module = { exports: {} }; modules.set(file, module);
    const output = ts.transpileModule(fs.readFileSync(file, 'utf8'), { compilerOptions: {
      module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020, esModuleInterop: true } });
    const req = id => {
      if (id === 'expo-constants') return { __esModule: true, default: { expoConfig: manifest } };
      if (id === 'expo-crypto') return { randomUUID: () => '10000000-0000-4000-8000-000000000001' };
      if (id.endsWith('integrationConfig')) return config;
      if (id === '@react-native-async-storage/async-storage') return storage;
      if (id === 'expo-secure-store') return { WHEN_UNLOCKED_THIS_DEVICE_ONLY: 'device',
        getItemAsync: async (k,o) => secure.get(o.keychainService + ':' + k) ?? null,
        setItemAsync: async (k,v,o) => secure.set(o.keychainService + ':' + k,v),
        deleteItemAsync: async (k,o) => secure.delete(o.keychainService + ':' + k) };
      if (id.endsWith('/authSession')) return { getAuthSessionGeneration: () => 1 };
      if (id.endsWith('/supabaseAuth')) return { getValidAuthSession: async () => ({ accessToken: 'SYNTHETIC' }) };
      if (id.startsWith('.')) return load(path.resolve(path.dirname(file), id) + '.ts');
      throw Error('unexpected dependency: ' + id);
    };
    vm.runInNewContext(output.outputText, { module, exports: module.exports, require: req,
      process: { env: {} }, URL, AbortController, setTimeout, clearTimeout, console,
      fetch: async (url, options) => {
        calls.push({ url, options });
        if (url.endsWith('/integration-test/ready')) {
          if (failReady) throw Error('SYNTHETIC_NETWORK_ERROR');
          return { ok: true, url, json: async () => ready };
        }
        return { ok: true, status: 200, url: redirect ? 'https://example.com/redirect' : url,
          json: async () => url.endsWith('/account') ? { user_id: '10000000-0000-4000-8000-000000000001' } :
            url.includes('/daily-life-events') ? [] : ({ synthetic: true }) };
      } }, { filename: file });
    return module.exports;
  }
  return { load, calls, data, secure };
}
test('missing and invalid integration settings fail closed; private HTTPS only', () => {
  assert.throws(() => config.fromEnvironment({ NOIE_APP_VARIANT: 'integration' }));
  assert.throws(() => config.fromEnvironment({ NOIE_APP_VARIANT: 'typo' }));
  for (const api of ['http://192.168.1.20', 'https://example.com', 'https://noie-backend.onrender.com',
    'https://user:pass@192.168.1.20', 'https://192.168.1.20/path', 'https://192.168.1.20?x=1']) {
    assert.throws(() => config.validate({ ...raw(), api }));
  }
  for (const change of [{ gp24: 'https://192.168.1.21' }, { auth: 'https://192.168.1.21' },
    { syntheticOnly: false }, { publishableKey: 'sb_secret_SYNTHETIC' }]) assert.throws(() => config.validate({ ...raw(), ...change }));
});
test('legacy build stays compatible; integration has separate identity and OTA disabled', () => {
  const factory = require('../app.config');
  const saved = { ...process.env };
  try {
    delete process.env.NOIE_APP_VARIANT;
    const legacy = factory(), original = require('../app.json').expo;
    for (const key of Object.keys(original)) assert.deepEqual(legacy[key], original[key]);
    Object.assign(process.env, { NOIE_APP_VARIANT: 'integration', NOIE_TEST_ENV_ID: 'iphone-test',
      NOIE_TEST_API_ORIGIN: raw().api, NOIE_TEST_AUTH_ORIGIN: raw().auth, NOIE_TEST_DAILY_ORIGIN: raw().daily,
      NOIE_TEST_GP24_ORIGIN: raw().gp24, NOIE_TEST_AUTH_PUBLISHABLE_KEY: raw().publishableKey, NOIE_TEST_SYNTHETIC_ONLY: '1' });
    const actual = factory();
    assert.equal(actual.ios.bundleIdentifier, config.TEST_APP_ID);
    assert.equal(actual.scheme, config.TEST_SLUG);
    assert.equal(actual.updates.enabled, false);
    assert.equal(actual.ios.infoPlist.NSAppTransportSecurity.NSAllowsArbitraryLoads, false);
    assert.ok(actual.ios.infoPlist.NSLocalNetworkUsageDescription);
  } finally {
    for (const key of Object.keys(process.env)) if (!(key in saved)) delete process.env[key];
    Object.assign(process.env, saved);
  }
});
test('runtime rejects absent manifest or incorrect app identity before I/O', () => {
  for (const changeManifest of [m => delete m.extra.noieEnvironment, m => m.ios.bundleIdentifier = 'production',
    m => m.scheme = 'noie', m => m.extra.noieEnvironment = { version: 1, mode: 'legacy' }]) {
    const h = harness({ changeManifest });
    assert.throws(() => h.load('src/constants/runtimeEnvironment.ts'));
    assert.equal(h.calls.length, 0);
  }
});
test('all writes require exact ready marker; no credentials sent before readiness', async () => {
  for (const options of [{ failReady: true }, { ready: { ...marker(), model_calls: 'enabled' } },
    { ready: { ...marker(), environment_id: 'another-test' } }, { ready: { ...marker(), auth_origin: 'https://example.com' } }]) {
    const h = harness(options), runtime = h.load('src/constants/runtimeEnvironment.ts');
    await assert.rejects(runtime.environmentFetch(raw().api + '/chat', { method: 'POST', headers: { Authorization: 'SYNTHETIC' } }));
    assert.equal(h.calls.length, 1);
    assert.equal(h.calls[0].options.headers, undefined);
    assert.equal(h.calls[0].options.body, undefined);
  }
});
test('runtime never dispatches production requests or social login', async () => {
  const h = harness(), runtime = h.load('src/constants/runtimeEnvironment.ts');
  await assert.rejects(runtime.environmentFetch('https://noie-backend.onrender.com/chat'));
  assert.throws(() => runtime.requireLegacySocialLogin());
  assert.equal(h.calls.length, 0);
});
test('valid private request checks readiness every time and rejects redirected results', async () => {
  const h = harness(), runtime = h.load('src/constants/runtimeEnvironment.ts');
  for (const origin of [raw().api, raw().auth]) await runtime.environmentFetch(origin + '/synthetic', { method: 'POST' });
  assert.equal(h.calls.length, 4);
  assert.ok(h.calls.every(c => c.options.redirect === 'error'));
  const redirected = harness({ redirect: true });
  await assert.rejects(redirected.load('src/constants/runtimeEnvironment.ts').environmentFetch(raw().api + '/chat'));
});
test('test chat storage and logout preserve existing production values', async () => {
  const h = harness(), store = h.load('src/noie/storage.ts'), auth = h.load('src/auth/authSessionStorage.web.ts');
  assert.equal(await store.loadStringValue('noie_sessions_v1'), null);
  await store.saveJsonValue('noie_sessions_v1', [{ synthetic: true }]);
  await auth.writeAuthMaterial({ accessToken: 'SYNTHETIC', refreshToken: 'SYNTHETIC', expiresAt: null });
  await auth.deleteAuthMaterial();
  assert.equal(h.data.get('noie_auth_session_v1'), 'PRODUCTION_UNTOUCHED');
  assert.equal(h.data.get('noie_sessions_v1'), 'PRODUCTION_UNTOUCHED');
  assert.ok(h.data.has('noie_test_iphone-test_noie_sessions_v1'));
});
test('native test Keychain never migrates or removes production credentials', async () => {
  const h = harness(), auth = h.load('src/auth/authSessionStorage.native.ts');
  assert.equal(await auth.readAuthMaterial(v => v), null);
  await auth.writeAuthMaterial({ refreshToken: 'SYNTHETIC', accessToken: 'SYNTHETIC', expiresAt: null });
  assert.ok(h.secure.has('noie.integration.iphone-test.refresh:noie_test_iphone-test_noie_auth_refresh_v1'));
  await auth.deleteAuthMaterial();
  assert.equal(h.secure.get('noie.auth.refresh:noie_auth_refresh_v1'), 'PRODUCTION_UNTOUCHED');
  assert.equal(h.data.get('noie_auth_session_v1'), 'PRODUCTION_UNTOUCHED');
});
test('Daily and GP24 clients use embedded integration endpoints, without EXPO_PUBLIC fallback', async () => {
  const h = harness();
  const client = h.load('src/noie/goalProgressApi.ts').createProgressCardClient(1);
  await client.targets();
  assert.equal(h.calls.length, 2);
  assert.ok(h.calls[1].url.startsWith(raw().gp24 + '/agent/goal-progress/'));
  const daily = h.load('src/noie/dailyRevisionApi.ts').createDailyRevisionClient(1);
  assert.equal((await daily.list()).length, 0);
  assert.equal(h.calls.length, 6);
  assert.ok(h.calls[5].url.startsWith(raw().daily + '/users/'));
  assert.ok(h.calls.every(c => !c.options.method || c.options.method === 'GET'));
});
test('integration launcher rejects missing settings before starting Expo', () => {
  const env = { ...process.env };
  for (const name of Object.keys(env)) if (name.startsWith('NOIE_TEST_')) delete env[name];
  const result = require('node:child_process').spawnSync(process.execPath, [path.join(root, 'scripts/startIntegration.cjs')],
    { env, encoding: 'utf8' });
  assert.equal(result.status, 1);
  assert.match(result.stderr, /settings incomplete/);
});
