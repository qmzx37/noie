const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const crypto = require('node:crypto');
const assert = require('node:assert/strict');
const { execFileSync } = require('node:child_process');
const ts = require('typescript');

const root = path.resolve(__dirname, '..');
const out = process.env.NOIE_RESTORE_OUTPUT;
const sha = bytes => crypto.createHash('sha256').update(bytes).digest('hex');
const clone = value => JSON.parse(JSON.stringify(value));
function frozen(file, expected) {
  assert.ok(file && expected, 'FROZEN_INPUT_AND_HASH_REQUIRED');
  const bytes = fs.readFileSync(file);
  assert.equal(sha(bytes), expected, 'FROZEN_INPUT_CHANGED');
  return JSON.parse(bytes);
}
assert.ok(out, 'ISOLATED_OUTPUT_REQUIRED');
const historical = frozen(process.env.NOIE_RESTORE_HISTORY, process.env.NOIE_RESTORE_HISTORY_SHA256);
const bound = frozen(process.env.NOIE_RESTORE_BOUND, process.env.NOIE_RESTORE_BOUND_SHA256);
const fixture = id => bound.cases.find(row => row.id.startsWith(id)).observations;
const expectedNotice = '이전 응답의 출처를 확인할 수 없어 표시를 보류했어요.';
const legacyNotice = '이전 제안의 출처를 확인할 수 없어 표시를 보류했어요.';
const rows = [], loaded = new Map();
const blocked = () => { throw Error('REAL_NETWORK_FORBIDDEN'); };
require('node:net').Socket.prototype.connect = blocked;
require('node:tls').connect = blocked;
global.fetch = blocked;

function source(relative) {
  const before = process.env.NOIE_RESTORE_BEFORE_REF;
  const bytes = before
    ? execFileSync('git', ['-c', `safe.directory=${path.dirname(root)}`, '-C', path.dirname(root), 'show', `${before}:mobile/${relative.replaceAll('\\', '/')}`])
    : fs.readFileSync(path.join(root, relative));
  loaded.set(relative, sha(bytes));
  return bytes.toString('utf8');
}
const app = source('App.tsx');
const ast = ts.createSourceFile('App.tsx', app, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
function find(predicate) {
  let result;
  (function visit(node) { if (predicate(node)) result = node.getText(ast); ts.forEachChild(node, visit); })(ast);
  assert.ok(result, 'APP_BOUNDARY_NOT_FOUND');
  return result;
}
// Read the exact initializer node rather than reconstructing function bodies.
function init(name) {
  let result;
  (function visit(node) { if (ts.isVariableDeclaration(node) && node.name.getText(ast) === name) result = node.initializer.getText(ast); ts.forEachChild(node, visit); })(ast);
  assert.ok(result, name); return result;
}
const constructor = find(node => ts.isObjectLiteralExpression(node) && node.properties.some(p => ts.isPropertyAssignment(p) && p.name.getText(ast) === 'dailyBackendSource'));
const fastConstructor = find(node => ts.isObjectLiteralExpression(node) && node.properties.some(p => ts.isPropertyAssignment(p) && p.name.getText(ast) === 'schedule' && p.initializer.getText(ast).includes('chatData.schedule')));
const saveEffect = find(node => ts.isArrowFunction(node) && node.parent && ts.isCallExpression(node.parent) && node.parent.expression.getText(ast) === 'useEffect' && node.getText(ast).includes('saveJsonValue(STORAGE_KEYS.sessions'));
function evaluate(text, box) {
  return vm.runInNewContext(ts.transpileModule(`(${text})`, { compilerOptions: { target: ts.ScriptTarget.ES2020, jsx: ts.JsxEmit.React } }).outputText, box);
}

function environment() {
  const modules = new Map(), disk = new Map(), writes = [], calls = [], events = [];
  const react = { createElement: (type, props, ...children) => ({ type, props: props || {}, children: children.flat(Infinity) }), Fragment: 'Fragment' };
  let lookup = () => { throw Error('UNEXPECTED_SOURCE_LOOKUP'); };
  function load(relative) {
    let file = path.resolve(root, relative);
    if (!path.extname(file)) file = ['.ts', '.tsx'].map(ext => file + ext).find(fs.existsSync);
    assert.ok(file && file.startsWith(root + path.sep));
    if (modules.has(file)) return modules.get(file).exports;
    const text = source(path.relative(root, file));
    const js = ts.transpileModule(text, { fileName: file, reportDiagnostics: true, compilerOptions: { target: ts.ScriptTarget.ES2020, module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.React, esModuleInterop: true } });
    assert.equal(js.diagnostics.length, 0);
    const module = { exports: {} }; modules.set(file, module);
    function req(id) {
      if (id === 'expo-constants') return require('./legacyManifest.cjs');
      if (id.endsWith('integrationConfig')) return require('../integrationConfig.js');
      if (id === 'react') return react;
      if (id === 'react-native') return { View: 'View', Text: 'Text', ScrollView: 'ScrollView', TextInput: 'TextInput', TouchableOpacity: 'TouchableOpacity', ActivityIndicator: 'ActivityIndicator', StyleSheet: { create: x => x }, Platform: { OS: 'web' } };
      if (id === '@react-native-async-storage/async-storage') return { getItem: async key => disk.get(key) ?? null, setItem: async (key, value) => { writes.push({ key, value }); disk.set(key, value); }, removeItem: async () => { throw Error('REMOVE_FORBIDDEN'); } };
      if (id.endsWith('ProjectFeature')) return { ProjectSidebarList: () => null };
      if (id.endsWith('appConstants')) return { API_BASE_URL: 'http://synthetic.invalid' };
      if (id.endsWith('/authSession') || id === './authSession') return { getAuthSessionGeneration: () => 1 };
      if (id.endsWith('/supabaseAuth') || id === './supabaseAuth') return { getValidAuthSession: async () => ({ accessToken: 'synthetic' }) };
      assert.ok(id.startsWith('.'), id);
      return load(path.relative(root, path.resolve(path.dirname(file), id)));
    }
    async function fetch(url, options = {}) {
      calls.push({ url, method: options.method || 'GET' });
      assert.ok(url.startsWith('http://synthetic.invalid/recommendations/display?'), 'WRITE_OR_UNEXPECTED_REQUEST');
      const response = await lookup(url);
      return { ok: response.status === 200, status: response.status, json: async () => clone(response.body) };
    }
    vm.runInNewContext(js.outputText, { module, exports: module.exports, require: req, Date, URL, AbortController, setTimeout, clearTimeout, fetch, console, process: { env: {} } }, { filename: file });
    return module.exports;
  }
  const helper = load('src/noie/restoredProposal.ts');
  const storage = load('src/noie/accountStorage.ts').createAccountStorage('noie_u_' + 'a'.repeat(64));
  const keys = load('src/constants/storageKeys.ts').STORAGE_KEYS;
  function makeMessage(data, card, id = 'fresh-assistant') {
    return clone(evaluate(data.schedule || !data.analysis ? fastConstructor : constructor, {
      chatData: data, analysis: data.analysis, assistantReply: data.reply, assistantMessageId: id,
      proposalViewForReply: load('src/noie/proposalView.ts').proposalViewForReply,
      resolvedTraceCandidate: card?.dailyTraceCandidate, dailyTraceStatus: card?.dailyTraceStatus,
      dailyTraceNotice: card?.dailyTraceNotice, routedMemoryPolicy: card?.dailyMemoryPolicy || { type: 'none' },
      routingResult: card?.saveRoutingResult || { route: 'none' }, trimmedText: data.analysis?.input || '',
      isDreamOrGoalType: load('src/features/dreams/dreamRoutingLogic.ts').isDreamOrGoalType,
      getDreamSavePromptKind: () => { throw Error('UNRELATED_DREAM_BRANCH'); }, message: { createdAt: '2026-11-25T00:00:00Z' },
    }));
  }
  async function save(session) {
    await evaluate(saveEffect, { isHydrated: true, STORAGE_KEYS: keys, sessions: [session], activeSessionId: session.id,
      dailyTraces: [], dailyLongRecords: [], dreamTorchId: 'controlled-torch', projects: [], projectMessages: [],
      saveJsonValue: storage.saveJsonValue, saveStringValue: storage.saveStringValue, console })();
    return storage.loadStringValue(keys.sessions);
  }
  async function restore() {
    const state = {};
    const box = { Date, console, STORAGE_KEYS: keys, loadStringValue: storage.loadStringValue,
      normalizeDailyTraces: x => x, repairRoutineTitlesFromOriginalText: x => x, normalizeDailyLongRecords: x => x,
      createEmptySession: () => { throw Error('EMPTY_SESSION'); }, createId: () => '', restoredProposalKeys: helper.restoredProposalKeys };
    for (const name of ['Sessions', 'ActiveSessionId', 'DailyTraces', 'DailyLongRecords', 'DreamTorchId', 'Projects', 'ProjectMessages', 'IsHydrated', 'RestoredSources']) box['set' + name] = value => { state[name] = value; };
    await evaluate(init('loadSavedData'), box)();
    return { session: state.Sessions[0], keys: state.RestoredSources, views: { sessionId: '', values: {} }, visit: {} };
  }
  function render(state) {
    const projected = evaluate(init('visibleChatSession'), { projectRestoredSession: helper.projectRestoredSession, activeSession: state.session, restoredSources: state.keys, restoredViews: state.views, restoredVisit: state.visit });
    const ui = load('src/features/chat/ChatFeature.tsx');
    const displayHelpers = { ...load('src/noie/saveDisplayLogic.ts'), ...load('src/noie/memoryLogic.ts'), ...load('src/features/dreams/dreamRoutingLogic.ts'), ...load('src/features/routines/routineRoutingLogic.ts') };
    const event = name => () => events.push(name);
    function expand(node) { if (!node || typeof node !== 'object') return node; if (typeof node.type === 'function') return expand(node.type({ ...node.props, children: node.children })); return { ...node, children: node.children.map(expand) }; }
    const tree = expand(react.createElement(ui.ChatScreen, { activeSession: projected, inputText: '', isHydrated: true, isSending: false, scrollViewRef: { current: null }, savingDailyTraceMessageIds: [], displayHelpers,
      onChangeInputText: event('input'), onSendMessage: event('chat'), onScheduleAction: event('schedule'), onToggleAdminView: event('admin'), onToggleSaveDecisionView: event('debug'), onConfirmDailyTrace: event('save'), onDismissDailyTrace: event('dismiss'), onContentSizeChange: event('layout') }));
    const nodes = node => !node || typeof node !== 'object' ? [] : [node, ...node.children.flatMap(nodes)];
    const all = nodes(tree);
    return { text: all.filter(n => n.type === 'Text').map(n => n.children.filter(x => typeof x === 'string').join('')).join('|'), notices: all.filter(n => n.props.testID === 'restored-proposal-notice').length, saveCards: all.filter(n => String(n.props.accessibilityLabel || '').startsWith('save-suggestion-')).length };
  }
  async function refresh(state) {
    state.views = { ...await helper.readRestoredProposals(state.session, state.keys, load('src/noie/proposalDisplayApi.ts').createProposalDisplayReader(1)), visit: state.visit };
  }
  return { helper, makeMessage, save, restore, render, refresh, calls, events, writes, disk, storage, keys, setLookup: fn => { lookup = fn; } };
}
function session(messages, id = 'controlled-session') { return { id, title: 'Controlled restoration', messages, createdAt: '2026-11-25T00:00:00Z', updatedAt: '2026-11-25T00:00:00Z' }; }
async function check(id, run) { try { rows.push({ id, status: 'PASS', observation: await run() }); } catch (error) { rows.push({ id, status: 'FAIL', error: String(error.stack) }); } }

(async () => {
  for (const item of historical.cases) await check(`U01_${item.label}_historical_restore`, async () => {
    const e = environment(), raw = clone(item.old_session), original = JSON.stringify(raw);
    const stored = await e.save(raw), writes = e.writes.length, state = await e.restore();
    const first = e.render(state); assert.ok(first.text.includes(expectedNotice));
    const assistant = raw.messages.find(m => m.role === 'assistant');
    assert.ok(!first.text.includes(assistant.reply)); assert.equal(first.saveCards, 0);
    assert.ok(first.text.includes(item.input), 'USER_MESSAGE_MUST_REMAIN');
    await e.refresh(state); const after = e.render(state);
    assert.equal(after.text, first.text); assert.equal(e.calls.length, 0); assert.equal(e.events.length, 0); assert.equal(e.writes.length, writes);
    assert.equal(await e.storage.loadStringValue(e.keys.sessions), stored); assert.equal(JSON.stringify(raw), original);
    assert.equal(JSON.stringify(state.session), original);
    await e.save(state.session); assert.equal(await e.storage.loadStringValue(e.keys.sessions), stored, 'SAVE_EFFECT_MUST_PERSIST_RAW_NOT_PROJECTION');
    return { first, after, sourceUnchanged: true, storageBytesUnchanged: true, sourceReads: 0, automaticEvents: 0, renderStorageWrites: 0, saveEffectWritesSameBytes: true };
  });
  for (const label of ['plain', 'report', 'schedule']) await check(`U02_${label}_fresh_then_restart`, async () => {
    const old = historical.cases.find(c => c.label === (label === 'schedule' ? 'plain' : label));
    const data = label === 'schedule' ? { reply: '일정 안내를 확인해 주세요.', analysis: null, state_summary: '합성 일정', schedule: { version: 'schedule-chat-v1', status: 'MENTION', intent: 'mention', questions: [] } } : clone(old.server_response);
    const card = label === 'report' ? old.old_session.messages.find(m => m.role === 'assistant') : undefined;
    const e = environment(), message = e.makeMessage(data, card), raw = session([{ id: 'user', role: 'user', text: old.input, createdAt: '2026-11-25T00:00:00Z' }, message]);
    assert.ok(!message.dailyBackendSource && !message.proposalView);
    const live = { session: raw, keys: e.helper.restoredProposalKeys([session([])]), views: { sessionId: '', values: {} }, visit: {} };
    const immediate = e.render(live); assert.ok(immediate.text.includes(data.reply)); assert.equal(immediate.notices, 0);
    if (label === 'report') { assert.equal(immediate.saveCards, 1); assert.ok(immediate.text.includes('오늘의 흔적에 남길까요?')); }
    const stored = await e.save(raw), writes = e.writes.length, state = await e.restore(), first = e.render(state);
    assert.ok(first.text.includes(expectedNotice)); assert.ok(!first.text.includes(data.reply)); assert.equal(first.saveCards, 0);
    await e.refresh(state); assert.equal(e.calls.length, 0); assert.equal(e.events.length, 0); assert.equal(e.writes.length, writes);
    assert.equal(await e.storage.loadStringValue(e.keys.sessions), stored); assert.equal(JSON.stringify(state.session), JSON.stringify(raw));
    return { fixtureType: label === 'schedule' ? 'controlled_schedule_response' : 'historical_response_through_current_message_constructor', immediate, firstAfterRestart: first, storedMessage: message, storageBytesUnchanged: true, sourceReads: 0, automaticEvents: 0 };
  });
  await check('U03_marker_only_existing_policy', async () => {
    const e = environment(), data = fixture('test_M02').seed;
    const message = { id: 'marker-only', role: 'assistant', text: data.reply, reply: data.reply, proposalView: { content_role: 'proposal', activity_evidence: 'not_established_by_this_proposal', execution_authority: 'none' }, createdAt: '2026-11-25' };
    await e.save(session([message])); const state = await e.restore(), first = e.render(state);
    assert.ok(first.text.includes(legacyNotice)); assert.ok(!first.text.includes(data.reply)); await e.refresh(state);
    assert.equal(e.calls.length, 0); assert.equal(e.events.length, 0); return first;
  });
  for (const id of ['test_M01', 'test_M02', 'test_M03', 'test_M04']) await check(`U04_${id}_existing_server_branch`, async () => {
    const data = fixture(id), e = environment(), message = e.makeMessage(data.seed);
    assert.ok(message.dailyBackendSource); const stored = await e.save(session([message])), writes = e.writes.length, state = await e.restore(), first = e.render(state);
    assert.ok(first.text.includes('표시 상태를 확인하고')); assert.ok(!first.text.includes(data.seed.reply));
    e.setLookup(async () => data.lookups[0]); await e.refresh(state); const after = e.render(state);
    if (data.lookups[0].body.state === 'allowed') assert.ok(after.text.includes(data.seed.reply));
    else { assert.ok(after.text.includes('현재 표시할 수 없는')); assert.ok(!after.text.includes(data.seed.reply)); }
    assert.equal(e.calls.length, 1); assert.equal(e.events.length, 0); assert.equal(e.writes.length, writes); assert.equal(await e.storage.loadStringValue(e.keys.sessions), stored);
    return { first, after, calls: e.calls, storageBytesUnchanged: true, recordedBackendResponse: true };
  });
  await check('U05_lookup_failure_is_not_restriction', async () => {
    const e = environment(), data = fixture('test_M03'); await e.save(session([e.makeMessage(data.seed)])); const state = await e.restore();
    e.setLookup(async () => ({ status: 503, body: {} })); await e.refresh(state); const actual = e.render(state);
    assert.ok(actual.text.includes('확인하지 못했어요')); assert.ok(!actual.text.includes('현재 표시할 수 없는')); assert.ok(!actual.text.includes(data.seed.reply)); return actual;
  });
  await check('U06_user_and_invalid_marker_no_reference', async () => {
    const e = environment(), raw = session([{ id: 'u', role: 'user', text: '사용자 원문 유지', createdAt: '2026-11-25' }, { id: 'a', role: 'assistant', text: '불완전 marker 응답', proposalView: { content_role: 'proposal' }, createdAt: '2026-11-25' }]);
    await e.save(raw); const state = await e.restore(), actual = e.render(state);
    assert.ok(actual.text.includes(raw.messages[0].text)); assert.ok(!actual.text.includes(raw.messages[1].text)); assert.ok(actual.text.includes(expectedNotice)); await e.refresh(state); assert.equal(e.calls.length, 0); return actual;
  });
  const result = { base: '93bf3b15d042a03823c70a694b4c937225295df8', beforeRef: process.env.NOIE_RESTORE_BEFORE_REF || null, cases: rows,
    counts: { PASS: rows.filter(r => r.status === 'PASS').length, FAIL: rows.filter(r => r.status === 'FAIL').length }, loadedSources: [...loaded].map(([file, sha256]) => ({ file, sha256 })),
    inputs: { history: process.env.NOIE_RESTORE_HISTORY, historySha256: process.env.NOIE_RESTORE_HISTORY_SHA256, bound: process.env.NOIE_RESTORE_BOUND, boundSha256: process.env.NOIE_RESTORE_BOUND_SHA256 },
    limits: ['Actual product constructors, save/hydration closures, projection, API and ChatScreen component via VM mocks; not a full React mount/browser.', 'Bound server responses replay stored RAM-ASGI evidence; Backend/DB not rerun.', 'Fresh unreferenced analysis envelopes deliberately reuse recorded old response values through the current constructor; no claim that authenticated current Backend omits IDs.', 'No button clicked, no live model, no actual HTTP server; synthetic auth/native widgets/storage.'] };
  fs.writeFileSync(out, JSON.stringify(result, null, 2), { flag: 'wx' }); console.log(JSON.stringify(result.counts)); process.exitCode = result.counts.FAIL ? 1 : 0;
})().catch(error => { console.error(error.stack); process.exitCode = 2; });
