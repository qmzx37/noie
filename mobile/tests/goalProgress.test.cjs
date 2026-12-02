// 기존 Node/TypeScript VM 방식. 실제 카드 이벤트를 합성 fetch/인증 경계에 연결합니다.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs'), path = require('node:path'), vm = require('node:vm');
const ts = require('typescript');
const root = path.resolve(__dirname, '..');
let blocked = 0;
const deny = () => { blocked++; throw Error('OFFLINE_NETWORK_FORBIDDEN'); };
require('node:net').Socket.prototype.connect = deny; require('node:tls').connect = deny;
global.fetch = deny;
const rows = [];
function check(name, fn) {
  if (process.env.NOIE_GP24_TEST_FILTER && !new RegExp(process.env.NOIE_GP24_TEST_FILTER).test(name)) return;
  test(name, async () => {
    try { await fn(); rows.push({ case: name, status: 'PASS' }); }
    catch (e) { rows.push({ case: name, status: 'FAIL', error: String(e.message).slice(0, 700) }); throw e; }
  });
}
process.on('exit', () => {
  if (process.env.NOIE_C_TEST_OUTPUT) fs.writeFileSync(path.join(process.env.NOIE_C_TEST_OUTPUT, 'results', (process.argv[2] || 'ui') + '.json'),
    JSON.stringify({ cases: rows, counts: { PASS: rows.filter(r => r.status === 'PASS').length, FAIL: rows.filter(r => r.status === 'FAIL').length },
      blocked_network_attempts: blocked, actual_servers: 0, browser: 'NOT_RUN', component_events: 'REACT_HOOK_MOCK', SSR: 'REACT_DOM_SERVER' }, null, 2), { flag: 'wx' });
});
const definition = { target_quantity: '100.000', unit: 'page', period_start: '2026-01-01', period_end: '2026-12-31', timezone: 'UTC' };
function sample(state) {
  return { state, definition, review: { request_id: '00000000-0000-4000-8000-000000000001', goal_id: 'goal-one', daily_id: 'daily-one',
    card_digest: 'a'.repeat(64), link_action_id: 'producer', existing_link_id: null,
    progress: { goal_statement: 'SYNTHETIC_GOAL_PRIVATE', before_quantity: '0.000', after_quantity: '20.001', before_state: 'unreported', after_state: 'unreported',
      evidence_status: 'MATCHED', arguments: { effects: [{ kind: 'apply' }], definition: null, completion_choice: null, unlink_link_id: null },
      records: [{ summary: 'SYNTHETIC_DAILY_PRIVATE', performed_on: '2026-11-01', unit: 'page', before_quantity: '0.000', after_quantity: '20.001', redacted: false }] } },
    current: { status: 'evaluated', reported_total: '0.000', reported_state: 'unreported', quantity_progress: { percent: '0.0' } },
    confirmation_digest: 'b'.repeat(64), steps: [] };
}
const response = (data, status = 200) => ({ ok: status >= 200 && status < 300, status, json: async () => data });
const wait = () => new Promise(setImmediate);
const deferred = () => { let resolve, reject; const promise = new Promise((a, b) => { resolve = a; reject = b; }); return { promise, resolve, reject }; };

function environment({ origin = 'http://127.0.0.1:19999', handler, realReact, platform = 'web' } = {}) {
  let generation = 1, uuid = 0, authCalls = 0;
  const listeners = new Set(), slots = new Map(), modules = new Map(), effects = [], calls = [];
  let context = '', cursor = 0;
  const hook = (init) => { const key = context + ':' + cursor++; if (!slots.has(key)) slots.set(key, init()); return [key, slots.get(key)]; };
  const react = realReact || {
    createElement: (type, props, ...children) => ({ type, props: props || {}, children: children.flat(Infinity) }), Fragment: 'Fragment',
    useState: (init) => { const [key, value] = hook(() => typeof init === 'function' ? init() : init); return [value, (next) => slots.set(key, typeof next === 'function' ? next(slots.get(key)) : next)]; },
    useRef: (init) => hook(() => ({ current: init }))[1],
    useEffect: (fn, deps) => { const [, state] = hook(() => ({ deps: null, cleanup: null }));
      if (!state.deps || deps.some((x, i) => x !== state.deps[i])) { effects.push(() => { state.cleanup?.(); state.cleanup = fn(); state.deps = deps; }); } },
  };
  const auth = { getAuthSessionGeneration: () => generation, subscribeAuthSession: (fn) => { listeners.add(fn); return () => listeners.delete(fn); } };
  function load(relative) {
    const file = path.join(root, relative); if (modules.has(file)) return modules.get(file).exports;
    const module = { exports: {} }; modules.set(file, module);
    const output = ts.transpileModule(fs.readFileSync(file, 'utf8'), { compilerOptions: {
      jsx: ts.JsxEmit.React, module: ts.ModuleKind.CommonJS, esModuleInterop: true, target: ts.ScriptTarget.ES2020 }, reportDiagnostics: true });
    assert.equal(output.diagnostics.length, 0);
    const req = id => {
      if (id === 'expo-constants') return require('./legacyManifest.cjs');
      if (id.endsWith('integrationConfig')) return require('../integrationConfig.js');
      if (id.endsWith('/runtimeEnvironment')) return load('src/constants/runtimeEnvironment.ts');
      if (id === 'react') return react;
      if (id === 'react-native') return { View: realReact ? 'div' : 'View', Text: realReact ? 'span' : 'Text',
        TouchableOpacity: realReact ? 'button' : 'TouchableOpacity', TextInput: realReact ? 'input' : 'TextInput', StyleSheet: { create: x => x }, Platform: { OS: platform } };
      if (id === 'expo-crypto') return { randomUUID: () => '00000000-0000-4000-8000-' + String(++uuid).padStart(12, '0') };
      if (id.endsWith('/authSession')) return auth;
      if (id.endsWith('/supabaseAuth')) return { getValidAuthSession: async () => { authCalls++; return { accessToken: 'SYNTHETIC_ACCESS_ONLY' }; } };
      if (id.endsWith('/goalProgressApi')) return load('src/noie/goalProgressApi.ts');
      throw Error('UNEXPECTED_DEPENDENCY:' + id);
    };
    vm.runInNewContext(output.outputText, { module, exports: module.exports, require: req,
      process: { env: { EXPO_PUBLIC_GP24_API_ORIGIN: origin } }, URL, AbortController, setTimeout, clearTimeout, console,
      fetch: async (url, options) => { calls.push({ url, ...options });
        if (handler) { const custom = handler(url, options, calls); if (custom !== undefined) return custom; }
        if (url.endsWith('/targets')) return response({ goals: [{ id: 'goal-one', label: 'SYNTHETIC_GOAL_PRIVATE' }], dailies: [{ id: 'daily-one', label: 'SYNTHETIC_DAILY_PRIVATE' }] });
        if (url.includes('/goals/')) return response({ current: { ...sample().current, contributions: [] }, definition });
        if (url.endsWith('/preview')) return response(sample());
        if (url.endsWith('/cards')) return response(sample('NOT_EXECUTED'));
        return response({ ...sample('COMPLETED'), current: { ...sample().current, reported_total: '20.001', quantity_progress: { percent: '20.0' } } });
      } }, { filename: file });
    return module.exports;
  }
  const api = load('src/noie/goalProgressApi.ts');
  const component = () => load('src/features/dreams/GoalProgressCard.tsx');
  function expand(node, key) {
    if (!node || typeof node !== 'object') return node;
    if (typeof node.type === 'function') {
      const before = [context, cursor]; context = key; cursor = 0;
      const result = node.type({ ...node.props, children: node.children }); [context, cursor] = before;
      return expand(result, key + '/render');
    }
    return { ...node, children: node.children.map((child, i) => expand(child, key + '/' + i)) };
  }
  const render = () => { const result = expand(react.createElement(component().GoalProgressPanel, { namespace: 'synthetic-account' }), 'root');
    effects.splice(0).forEach(fn => fn()); return result; };
  const nodes = tree => !tree || typeof tree !== 'object' ? [] : [tree, ...tree.children.flatMap(nodes)];
  const click = label => { const button = nodes(render()).find(n => n.props.accessibilityLabel === label);
    assert.ok(button, 'missing button ' + label); if (!button.props.disabled) button.props.onPress(); return button; };
  const choose = async (label, text) => { const button = nodes(render()).find(n => n.props.accessibilityLabel?.startsWith(label + ':'));
    assert.ok(button); button.props.onPress(); const option = nodes(render()).find(n => n.props.accessibilityRole === 'radio' && JSON.stringify(n.children).includes(text));
    assert.ok(option, text); option.props.onPress(); await wait(); };
  const input = (label, value) => { const node = nodes(render()).find(n => n.props.accessibilityLabel === label); assert.ok(node); node.props.onChangeText(value); };
  const text = () => JSON.stringify(render());
  return { api, component, render, nodes, click, choose, input, text, calls, get authCalls() { return authCalls; },
    changeUser: () => { generation++; listeners.forEach(fn => fn(null)); }, generation: () => generation };
}

async function readyUI(options) {
  const e = environment(options); e.render(); e.click('대상 불러오기'); await wait();
  await e.choose('목표', 'SYNTHETIC_GOAL_PRIVATE'); await e.choose('일상 기록', 'SYNTHETIC_DAILY_PRIVATE');
  e.input('반영 후 수행량', '20.001'); e.input('수행 날짜 (YYYY-MM-DD)', '2026-11-01'); e.click('직접 수행했다고 보고합니다');
  e.click('반영 내용 검토'); await wait(); return e;
}

check('missing origin fails closed before auth or fetch', async () => {
  const e = environment({ origin: '' }); await assert.rejects(e.api.createProgressCardClient(1).targets());
  assert.equal(e.calls.length, 0); assert.equal(e.authCalls, 0);
});
check('production and malformed origins rejected; no Render fallback', () => {
  const { api } = environment();
  for (const origin of ['https://noie-backend.onrender.com', 'https://example.supabase.co', 'http://192.168.1.2', 'http://localhost/path', 'http://user:pass@localhost']) assert.throws(() => api.progressOrigin(origin));
  assert.equal(api.progressOrigin('https://192.168.1.2:9443'), 'https://192.168.1.2:9443');
});
check('decimal payload round trip preserves strings without float computation', async () => {
  const e = environment(); const body = { amount: '999999999999999.999', minimum: '0.001' };
  await e.api.createProgressCardClient(1).preview(body);
  assert.deepEqual(JSON.parse(e.calls[0].body), body); assert.equal(e.calls[0].method, 'POST');
});
check('401 write is sent once, no automatic refresh/replay', async () => {
  const e = environment({ handler: () => response({}, 401) }); await assert.rejects(e.api.createProgressCardClient(1).retry('id', 'a'.repeat(64)));
  assert.equal(e.calls.length, 1); assert.equal(e.authCalls, 1);
});
check('lost write response is not retried', async () => {
  const e = environment({ handler: () => { throw Error('SYNTHETIC_TRANSPORT_LOSS'); } });
  await assert.rejects(e.api.createProgressCardClient(1).confirm('id', 'a'.repeat(64), 'b'.repeat(64))); assert.equal(e.calls.length, 1);
});
check('409 exposes only a known recheck code, not arbitrary server text', async () => {
  const e = environment({ handler: () => response({ detail: 'reconfirm_required' }, 409) });
  await assert.rejects(e.api.createProgressCardClient(1).retry('id', 'a'.repeat(64)), error => error.code === 'reconfirm_required');
  const other = environment({ handler: () => response({ detail: 'PRIVATE_SERVER_ERROR' }, 409) });
  await assert.rejects(other.api.createProgressCardClient(1).retry('id', 'a'.repeat(64)), error => error.code === undefined && !error.message.includes('PRIVATE'));
});
check('account generation rejects before send and late response', async () => {
  const d = deferred(); const e = environment({ handler: () => d.promise }); const client = e.api.createProgressCardClient(1);
  const pending = client.targets(); await wait(); e.changeUser(); d.resolve(response({})); await assert.rejects(pending);
  await assert.rejects(client.targets()); assert.equal(e.calls.length, 1);
});
check('mount and rerender do not fetch/register/execute', () => {
  const e = environment(); e.render(); e.render(); assert.equal(e.calls.length, 0);
});
check('real card preview event only previews; exact quantity retained', async () => {
  const e = await readyUI(); assert.equal(e.calls.filter(c => c.method === 'POST').length, 1);
  assert.ok(e.calls.at(-1).url.endsWith('/preview')); assert.equal(JSON.parse(e.calls.at(-1).body).effects[0].quantity_after, '20.001');
  assert.ok(e.text().includes('20.001')); assert.ok(e.text().includes('100.000'));
});
check('single confirmation runs prepare and confirm once; double click blocked', async () => {
  const e = await readyUI(); const n = e.calls.length;
  e.click('확인하고 반영'); e.click('확인하고 반영'); await wait();
  assert.equal(e.calls.length - n, 2); assert.ok(e.calls[n].url.endsWith('/cards')); assert.ok(e.calls[n + 1].url.endsWith('/confirm-execute'));
  assert.ok(e.text().includes('요청한 처리를 마쳤습니다.')); e.render(); assert.equal(e.calls.length - n, 2);
});
check('one card can request quantity plus explicit reported completion, not automatic 100 percent', async () => {
  const e = await readyUI(); await e.choose('함께 반영할 자기 보고 상태', '완료했다고 보고함');
  e.click('반영 내용 검토'); await wait(); const draft = JSON.parse(e.calls.at(-1).body);
  assert.equal(draft.effects.length, 2); assert.equal(draft.effects[0].quantity_after, '20.001');
  assert.deepEqual(draft.effects[1], { kind: 'set_state', reported_state_after: 'completed' });
});
check('cancel preview creates no Action or domain effect', async () => {
  const e = await readyUI(); const n = e.calls.length; e.click('남은 실행 취소'); await wait(); assert.equal(e.calls.length, n);
  assert.ok(!e.text().includes('확인하고 반영'));
});
check('stale response asks for recheck without confirming or automatic replay', async () => {
  const e = await readyUI({ handler: url => url.endsWith('/cards') ? response({ detail: 'reconfirm_required' }, 409) : undefined });
  e.click('확인하고 반영'); await wait(); const n = e.calls.length;
  assert.ok(e.text().includes('새로 검토해 주세요.')); assert.equal(e.calls.filter(c => c.url.endsWith('/confirm-execute')).length, 0);
  e.render(); assert.equal(e.calls.length, n);
});
check('partial success shown; only explicit retry sends the next write', async () => {
  const e = await readyUI({ handler: url => url.endsWith('/confirm-execute') ? response({ ...sample('LINKED_NOT_APPLIED'), link_status: 'active' }) : undefined });
  e.click('확인하고 반영'); await wait(); const n = e.calls.length;
  assert.ok(e.text().includes('연결은 유지되지만 수행량은 반영하지 못했습니다.'));
  e.render(); assert.equal(e.calls.length, n); e.click('명시적 재시도'); await wait();
  assert.equal(e.calls.length, n + 1); assert.ok(e.calls.at(-1).url.endsWith('/retry'));
});
check('lost response UI is UNKNOWN without stale approved totals or auto resend', async () => {
  const e = await readyUI({ handler: (url) => {
    if (url.endsWith('/targets')) return response({ goals: [{ id: 'goal-one', label: 'SYNTHETIC_GOAL_PRIVATE' }], dailies: [{ id: 'daily-one', label: 'SYNTHETIC_DAILY_PRIVATE' }] });
    if (url.includes('/goals/')) return response({ current: { ...sample().current, contributions: [] }, definition });
    if (url.endsWith('/preview')) return response(sample());
    if (url.endsWith('/cards')) return response(sample('NOT_EXECUTED'));
    throw Error('SYNTHETIC_RESPONSE_LOSS');
  } });
  e.click('확인하고 반영'); await wait(); const n = e.calls.length; const text = e.text();
  assert.ok(text.includes('저장 결과를 확인하지 못했습니다.')); assert.ok(!text.includes('SYNTHETIC_GOAL_PRIVATE')); assert.ok(!text.includes('20.001'));
  e.render(); assert.equal(e.calls.length, n);
});
check('redacted response cannot restore old private card display', () => {
  const e = environment(); const result = { ...sample('COMPLETED'), review_redacted: true, current: { status: 'evaluation_blocked' } };
  const text = JSON.stringify(e.component().ProgressConfirmation({ result }));
  assert.ok(!text.includes('SYNTHETIC_GOAL_PRIVATE')); assert.ok(!text.includes('SYNTHETIC_DAILY_PRIVATE')); assert.ok(text.includes('평가 보류'));
});
check('logout clears private card immediately', async () => {
  const e = await readyUI(); assert.ok(e.text().includes('SYNTHETIC_GOAL_PRIVATE')); e.changeUser(); assert.equal(e.render(), null);
});
check('late prepare after logout cannot approve or execute in another account', async () => {
  const d = deferred(); const e = await readyUI({ handler: url => url.endsWith('/cards') ? d.promise : undefined });
  e.click('확인하고 반영'); await wait(); e.changeUser(); d.resolve(response(sample('NOT_EXECUTED'))); await wait();
  assert.equal(e.render(), null); assert.equal(e.calls.filter(c => c.url.endsWith('/confirm-execute')).length, 0);
});
check('result refresh redaction replaces the entire old card and target labels', async () => {
  const e = await readyUI({ handler: url => /\/cards\/[^/]+$/.test(url) ? response({ ...sample('COMPLETED'), review_redacted: true, current: { status: 'evaluation_blocked' } }) : undefined });
  e.click('확인하고 반영'); await wait(); e.click('결과 확인'); await wait();
  assert.ok(e.text().includes('이전 카드 내용을 가렸습니다.')); assert.ok(!e.text().includes('SYNTHETIC_GOAL_PRIVATE'));
  assert.ok(!e.text().includes('SYNTHETIC_DAILY_PRIVATE')); assert.ok(!e.text().includes('20.001'));
});
check('downward completed correction has no hidden keep/reopen default', async () => {
  const e = environment({ handler: url => url.includes('/goals/') ? response({ current: { ...sample().current, reported_state: 'completed',
    contributions: [{ root_event_id: 'root', daily_life_event_id: 'daily-one', performed_on: '2026-11-01', quantity: '20.000', link_id: 'link' }] }, definition }) : undefined });
  e.render(); e.click('대상 불러오기'); await wait(); await e.choose('목표', 'SYNTHETIC_GOAL_PRIVATE'); await e.choose('일상 기록', 'SYNTHETIC_DAILY_PRIVATE');
  await e.choose('처리', '수행량 정정'); await e.choose('기존 수행 기록', '2026-11-01 · 20.000'); e.input('반영 후 수행량', '10.000'); e.click('직접 수행했다고 보고합니다');
  assert.ok(e.text().includes('하향 정정 후 상태 (필수): 선택'));
  await e.choose('하향 정정 후 상태 (필수)', '진행 중으로 재개'); e.click('반영 내용 검토'); await wait();
  const draft = JSON.parse(e.calls.at(-1).body); assert.equal(draft.completion_choice, 'reopen_to_in_progress');
  assert.equal(draft.effects[0].quantity_after, '10.000');
});
check('all partial/finalize failure labels describe saved effects distinctly', () => {
  const e = environment(); const labels = ['LINK_FAILED_PROGRESS_NOT_RUN', 'LINK_COMMITTED_FINALIZE_FAILED', 'LINKED_NOT_APPLIED', 'APPLIED_FINALIZE_PENDING'];
  const displays = labels.map(state => JSON.stringify(e.component().ProgressConfirmation({ result: { ...sample(state), review: undefined } })));
  assert.equal(new Set(displays).size, labels.length); assert.ok(displays[1].includes('연결은 저장됐지만')); assert.ok(displays[3].includes('수행량은 저장됐지만'));
});
check('null progress never becomes zero or last approved percent', () => {
  const e = environment(); const text = JSON.stringify(e.component().ProgressConfirmation({ result: {
    ...sample('HISTORICAL_COMPLETION'), current: { status: 'needs_review', quantity_progress: { percent: null }, reported_total: null, last_approved_percent: '80.0' }, receipt_is_historical: true } }));
  assert.ok(text.includes('평가 보류')); assert.ok(!text.includes('80.0%')); assert.ok(!text.includes('0%')); assert.ok(text.includes('과거 기록'));
});
check('Action completed, reported Goal completed and numeric percent are independent', () => {
  const e = environment(); const text = JSON.stringify(e.component().ProgressConfirmation({ result: { ...sample('COMPLETED'), current: {
    status: 'evaluated', reported_total: '20.001', reported_state: 'completed', quantity_progress: { percent: '20.0' } } } }));
  assert.ok(text.includes('20.0%')); assert.ok(text.includes('완료했다고 보고함')); assert.ok(!text.includes('100%'));
});
check('real React SSR renders the confirmation without browser or requests', () => {
  const React = require('react'); const { renderToStaticMarkup } = require('react-dom/server');
  const e = environment({ realReact: React });
  const html = renderToStaticMarkup(React.createElement(e.component().ProgressConfirmation, { result: sample() }));
  assert.ok(html.includes('SYNTHETIC_GOAL_PRIVATE')); assert.ok(html.includes('20.001')); assert.equal(e.calls.length, 0);
});

function realWebControl(node) {
  const React = require('react'); const Web = require('react-native-web');
  return require('react-dom/server').renderToStaticMarkup(React.createElement(Web.TouchableOpacity, node.props,
    React.createElement(Web.Text, null, 'synthetic control')));
}
check('real RN Web checkbox exposes checked state before and after actual callback', () => {
  const e = environment();
  const checkbox = () => e.nodes(e.render()).find(n => n.props.accessibilityRole === 'checkbox');
  assert.ok(realWebControl(checkbox()).includes('aria-checked="false"'));
  e.click('직접 수행했다고 보고합니다');
  assert.ok(realWebControl(checkbox()).includes('aria-checked="true"'));
  assert.equal(checkbox().props.accessibilityState.checked, true);
  e.click('직접 수행했다고 보고합니다');
  assert.ok(realWebControl(checkbox()).includes('aria-checked="false"'));
  assert.equal(e.calls.length, 0);
});
check('real RN Web radio retains selected state through the actual choice callback', async () => {
  const e = environment();
  await e.choose('처리', '수행량 정정');
  const button = e.nodes(e.render()).find(n => n.props.accessibilityLabel?.startsWith('처리:'));
  button.props.onPress();
  const radios = e.nodes(e.render()).filter(n => n.props.accessibilityRole === 'radio');
  const selected = radios.filter(n => n.props.accessibilityState.checked);
  assert.equal(selected.length, 1);
  assert.ok(realWebControl(selected[0]).includes('aria-checked="true"'));
  assert.ok(radios.filter(n => !n.props.accessibilityState.checked).every(n => realWebControl(n).includes('aria-checked="false"')));
  assert.equal(e.calls.length, 0);
});
check('native checkbox callback keeps accessibilityState without web-only props', () => {
  const e = environment({ platform: 'ios' }); e.click('직접 수행했다고 보고합니다');
  const checkbox = e.nodes(e.render()).find(n => n.props.accessibilityRole === 'checkbox');
  assert.equal(checkbox.props.accessibilityState.checked, true);
  assert.equal(Object.hasOwn(checkbox.props, 'accessibilityChecked'), false);
  assert.equal(e.calls.length, 0);
});
