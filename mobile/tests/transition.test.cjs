const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const ts = require('typescript');
const root = path.resolve(process.env.NOIE_H12_SUBJECT || path.resolve(__dirname, '..'));
function transport(fetch, overrides = {}, online = true) {
  let generation = 0;
  const session = { accessToken: 'synthetic' };
  const mocks = {
    '../constants/runtimeEnvironment': require('./legacyRuntime.cjs')(fetch),
    './authSession': { getAuthSessionGeneration: () => generation, getAuthSessionRevision: () => 1,
      loadAuthSession: async () => session, clearAuthSession: async () => {} },
    './supabaseAuth': { getValidAuthSession: async () => session, refreshAuthSession: async () => session,
      LOGIN_REQUIRED_MESSAGE: 'LOGIN_REQUIRED', ...overrides },
  };
  const module = { exports: {} };
  vm.runInNewContext(ts.transpileModule(fs.readFileSync(path.join(root, 'src/auth/chatAuthFetch.ts'), 'utf8'),
    { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 } }).outputText,
  { module, exports: module.exports, require: id => mocks[id], fetch, AbortController, Response, TypeError, setTimeout, clearTimeout, navigator: { onLine: online } });
  return { ...module.exports, logout: () => generation++ };
}
const response = (status = 200) => new Response('{}', { status });
test('H01: transport has a bounded deadline without an automatic resend', async () => {
  let calls = 0;
  const api = transport(() => { calls++; return new Promise(() => {}); });
  const outcome = await Promise.race([api.fetchChatWithAuth('/chat', '{}', { timeoutMs: 15 }).then(() => 'unexpected', e => e.kind),
    new Promise(resolve => setTimeout(() => resolve('unbounded'), 80))]);
  assert.equal(outcome, 'timeout'); assert.equal(calls, 1);
});
test('H02: late success from another auth generation is rejected', async () => {
  let resolve;
  const api = transport(() => new Promise(r => { resolve = r; }));
  const pending = api.fetchChatWithAuth('/chat', '{}');
  await new Promise(setImmediate); api.logout(); resolve(response());
  await assert.rejects(pending, /LOGIN_REQUIRED/);
});
test('H03: a deadline during authentication never dispatches a late request', async () => {
  let resolve, calls = 0;
  const api = transport(async () => { calls++; return response(); }, { getValidAuthSession: () => new Promise(r => { resolve = r; }) });
  const pending = api.fetchChatWithAuth('/chat', '{}', { timeoutMs: 15 });
  const outcome = await Promise.race([pending.then(() => 'unexpected', e => e.kind), new Promise(r => setTimeout(() => r('unbounded'), 80))]);
  resolve({ accessToken: 'late' }); await new Promise(setImmediate);
  assert.equal(outcome, 'timeout'); assert.equal(calls, 0);
});
test('H04: one 401 refresh retains the exact body and has no additional retry', async () => {
  const calls = []; let refreshes = 0;
  const api = transport(async (_, init) => { calls.push(init.body); return response(calls.length === 1 ? 401 : 200); },
    { refreshAuthSession: async () => { refreshes++; return { accessToken: 'new' }; } });
  assert.equal((await api.fetchChatWithAuth('/chat', '{"request_id":"original"}')).status, 200);
  assert.deepEqual(calls, ['{"request_id":"original"}', '{"request_id":"original"}']); assert.equal(refreshes, 1);
});
test('H05: response body timeout is not completion', async () => {
  const api = transport(async () => response());
  await assert.rejects(api.readChatJson({ json: () => new Promise(() => {}) }, 10), e => e.kind === 'timeout');
});
test('H06: account generation is fenced through body consumption', async () => {
  const api = transport(async () => response()); const received = await api.fetchChatWithAuth('/chat', '{}');
  api.logout(); await assert.rejects(api.readChatJson(received), /LOGIN_REQUIRED/);
});
function product(mocks = {}) {
  const cache = new Map();
  function load(file) {
    if (cache.has(file)) return cache.get(file);
    const module = { exports: {} }; cache.set(file, module.exports);
    vm.runInNewContext(ts.transpileModule(fs.readFileSync(file, 'utf8'), { compilerOptions: {
      module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 } }).outputText, {
      module, exports: module.exports, require: id => id in mocks ? mocks[id] : load(path.resolve(path.dirname(file), id + '.ts')),
      setTimeout, clearTimeout,
    }, { filename: file }); return module.exports;
  }
  return name => load(path.join(root, 'src/noie', name + '.ts'));
}
const rid = '00000000-0000-4000-8000-000000000012';
const original = { id: 'user', role: 'user', text: '지금 도서관에 있어.', createdAt: '2026-11-30T01:00:00Z' };
const pending = { requestId: rid, accountNamespace: 'owner', sessionId: 'session', userMessageId: original.id,
  originalText: original.text, createdAt: original.createdAt };
const failed = { id: 'assistant', role: 'assistant', text: 'preparing', isLoading: true, pendingChat: pending, createdAt: original.createdAt };
const session = () => ({ id: 'session', title: 'Test', messages: [original, failed] });
test('H07: lookup requires unique owner, session and unchanged exact source; ordinary numbers are not commands', () => {
  const { pendingResultTarget, isResultLookup } = product()('pendingChat');
  assert.equal(pendingResultTarget(session(), 'owner').id, 'assistant');
  assert.equal(pendingResultTarget(session(), 'other'), undefined);
  assert.equal(pendingResultTarget({ ...session(), id: 'other' }, 'owner'), undefined);
  assert.equal(pendingResultTarget({ ...session(), messages: [{ ...original, text: 'changed' }, failed] }, 'owner'), undefined);
  assert.equal(pendingResultTarget({ ...session(), messages: [original, failed, { ...failed, id: 'duplicate' }] }, 'owner'), undefined);
  assert.ok(isResultLookup('이전 요청 결과를 확인해줘'));
  for (const text of ['2', '2번', '2개 했어', '응', '다시 해줘']) assert.equal(isResultLookup(text), false);
});
test('H08: interrupted restoration is screen-only, not an endless spinner or a success/card', () => {
  const api = product()('restoredProposal'); const source = session(); const bytes = JSON.stringify(source);
  const shown = api.projectRestoredSession(source, api.restoredProposalKeys([source]), { sessionId: '', values: {} }, {});
  assert.equal(shown.messages[1].isLoading, false); assert.match(shown.messages[1].error, /확인되지/);
  assert.equal(shown.messages[1].dailyTraceStatus, undefined); assert.equal(JSON.stringify(source), bytes);
  assert.equal(api.projectRestoredSession(source, new Set(), { sessionId: '', values: {} }, {}).messages[1].isLoading, true);
});
test('H09: request id is persisted before dispatch and recovery never posts /chat', async () => {
  const calls = [], prepared = [];
  const load = product({ '../constants/appConstants': { API_BASE_URL: 'http://isolated.invalid' },
    'expo-crypto': { randomUUID: () => rid }, '../auth/chatAuthFetch': {
      ChatConnectionError: class extends Error {},
      fetchChatWithAuth: async (url, body) => { calls.push([url, JSON.parse(body), prepared.length]); return { ok: true, json: async () => ({}) }; },
      readChatJson: async () => ({ reply: 'sealed', request_id: rid, conversation_id: 'conversation', user_message_id: 'source' }),
    } });
  const api = load('noieApi');
  await api.requestChatReply(original.text, [], { onPrepared: async id => prepared.push(id) });
  assert.equal(calls[0][1].request_id, rid); assert.equal(calls[0][2], 1);
  await api.recoverChatReply(rid); assert.ok(calls[1][0].endsWith(`/chat/requests/${rid}/recover`));
  await assert.rejects(api.requestChatReply('new', [], { onPrepared: async () => { throw Error('disk failure'); } }), /disk failure/);
  assert.equal(calls.length, 2);
});
test('H10: actual project send handler preserves the request then performs only explicit result lookup', async () => {
  const file=fs.readFileSync(path.join(root,'App.tsx'),'utf8');
  const ast=ts.createSourceFile('App.tsx',file,ts.ScriptTarget.Latest,true,ts.ScriptKind.TSX);let expression;
  (function visit(n){if(ts.isVariableDeclaration(n)&&n.name.getText(ast)==='sendProjectMessage')expression=n.initializer.getText(ast);ts.forEachChild(n,visit);})(ast);
  assert.ok(expression);
  const helper=product()('pendingChat');let serial=0,calls=0,lookups=0,drafts=0,state=[];const disk=[];
  class Connection extends Error {}
  const box={...helper,activeProject:{id:'project',title:'Test',goal:'Goal'},projectMessages:[],projectInputText:'지금 시작할래.',isProjectSending:false,
    projectSourceSession: product()('restoredProposal').projectSourceSession, projectResultSelection: {current:null},
    accountNamespace:'owner',createId:()=>String(++serial),getAuthSessionGeneration:()=>0,
    setProjectInputText:()=>{},setIsProjectSending:value=>{box.isProjectSending=value;},setProjects:()=>{},
    setProjectMessages:value=>{state=typeof value==='function'?value(state):value;},
    requestProjectChatReply:async(text,messages,project,prepared)=>{await prepared(rid);calls++;throw new Connection('unreachable');},
    saveJsonValue:async(key,value)=>{disk.push(JSON.parse(JSON.stringify(value)));},STORAGE_KEYS:{projectMessages:'existing-project-key'},
    ChatConnectionError:Connection,ChatPermissionError:class extends Error {},
    recoverChatReply:async id=>{assert.equal(id,rid);lookups++;return {reply:'sealed project result',conversation_id:'c',user_message_id:'m'};},
    proposalViewForReply:()=>undefined,
    hasProjectCheckpointDraftContent:()=>false,setPendingProjectCheckpointDraft:()=>{drafts++;},
  };
  const send=vm.runInNewContext(ts.transpileModule('('+expression+')',{compilerOptions:{target:ts.ScriptTarget.ES2020}}).outputText,box);
  await send();assert.equal(calls,1);assert.equal(lookups,0);assert.equal(disk[0][1].pendingChat.requestId,rid);
  const source=JSON.stringify(state[0]);
  assert.equal(state[1].pendingChat.requestId,rid);assert.equal(state[1].isLoading,false);
  box.projectMessages=state;
  await send('이전 요청 결과를 확인해줘');
  assert.equal(calls,1);assert.equal(lookups,1);assert.equal(drafts,0);assert.equal(JSON.stringify(state[0]),source);
  assert.equal(state[1].content,'sealed project result');assert.equal(state[1].pendingChat,undefined);
});
test('HX01: multiple pending results require a current explicit selection; reload and owner changes do not select', () => {
  const api=product()('pendingChat');
  const other={...failed,id:'second',pendingChat:{...pending,requestId:'00000000-0000-4000-8000-000000000013'}};
  const s={...session(),messages:[original,failed,other]};
  const choose=api.selectPendingResult || ((s,owner)=>({target:api.pendingResultTarget(s,owner),reply:'legacy_no_selection'}));
  const list=choose(s,'owner',1,'이전 요청 결과를 확인해줘');
  assert.equal(list.target,undefined);assert.match(list.reply,/2번/);
  assert.equal(api.selectPendingResult(s,'owner',1,'2번 이전 요청 결과를 확인해줘',list.selection).target.id,'second');
  for(const prior of [undefined,{...list.selection,generation:2},{...list.selection,namespace:'other'},{...list.selection,expiresAt:0}])
    assert.equal(api.selectPendingResult(s,'owner',1,'2번 이전 요청 결과를 확인해줘',prior).target,undefined);
  assert.equal(api.isResultLookup('2번'),false);
  const changed={...s,messages:[{...original,text:'changed'},failed,other]};
  assert.equal(api.selectPendingResult(changed,'owner',1,'2번 이전 요청 결과를 확인해줘',list.selection).target,undefined);
});
test('HX02: project restoration uses the same current source policy, without modifying saved originals', () => {
  const api=product()('restoredProposal');
  const messages=[{id:'u',projectId:'p',role:'user',content:'질문',createdAt:'original'},
    {id:'a',projectId:'p',role:'assistant',content:'old result',createdAt:'original',dailyBackendSource:{conversationId:'c',messageId:'m'}}];
  if (!api.projectSourceSession) {
    const app=ts.createSourceFile('App.tsx',fs.readFileSync(path.join(root,'App.tsx'),'utf8'),ts.ScriptTarget.Latest,true,ts.ScriptKind.TSX);let init;
    (function visit(n){if(ts.isVariableDeclaration(n)&&n.name.getText(app)==='activeProjectMessages')init=n.initializer.getText(app);ts.forEachChild(n,visit);})(app);
    const displayed=vm.runInNewContext(ts.transpileModule('('+init+')',{compilerOptions:{target:ts.ScriptTarget.ES2020}}).outputText,
      {useMemo:fn=>fn(),activeProjectId:'p',projectMessages:messages,restoredProjectMessages:new Set(messages.map(m=>m.id)),PENDING_CHAT_NOTICE:'uncertain'});
    assert.notEqual(displayed[1].content,'old result');return;
  }
  const bytes=JSON.stringify(messages),source=api.projectSourceSession('p',messages),keys=api.restoredProposalKeys([source]),visit={};
  const show=values=>api.projectRestoredProject(source,messages,keys,{sessionId:'p',visit,values},visit);
  assert.notEqual(show({})[1].content,'old result');
  assert.equal(show({'c:m':{state:'allowed',reply:'verified'}})[1].content,'verified');
  assert.notEqual(show({'c:m':{state:'restricted'}})[1].content,'old result');
  assert.match(show({'c:m':{state:'unavailable'}})[1].content,/확인하지 못/);
  assert.equal(api.projectRestoredProject(source,messages,keys,{sessionId:'p',visit:{},values:{'c:m':{state:'allowed',reply:'old result'}}},visit)[1].content.includes('old result'),false);
  assert.equal(JSON.stringify(messages),bytes);
  const collision=[...messages,{...messages[1],projectId:'other',stateSummary:'other project'}];
  const safe=api.projectRestoredProject(source,collision,keys,{sessionId:'p',visit,values:{'c:m':{state:'allowed',reply:'verified'}}},visit);
  assert.equal(safe[1].projectId,'p');assert.notEqual(safe[1].stateSummary,'other project');
});
test('HX03: fresh source-bound replies enter readback on reconnect, not automatic writes or offline local-save blocking', () => {
  const app=ts.createSourceFile('App.tsx',fs.readFileSync(path.join(root,'App.tsx'),'utf8'),ts.ScriptTarget.Latest,true,ts.ScriptKind.TSX);let effect;
  (function visit(n){if(ts.isCallExpression(n)&&n.expression.getText(app)==='useEffect'&&n.arguments[0]?.getText(app).includes('window.addEventListener("online"'))effect=n.arguments[0].getText(app);ts.forEachChild(n,visit);})(app);
  const events={};let keys=new Set(),projectIds=new Set(),writes=0;
  const box={window:{addEventListener:(name,fn)=>{events[name]=fn;},removeEventListener:()=>{}},
    sessions:[{id:'s',messages:[{id:'a',role:'assistant',dailyBackendSource:{conversationId:'c',messageId:'m'}}]}],
    projectMessages:[{id:'p',role:'assistant',content:'body',dailyBackendSource:{conversationId:'c',messageId:'p'}}],
    proposalSourceKey:product()('restoredProposal').proposalSourceKey,
    setConnectionVisit:()=>{},setRestoredSources:fn=>{keys=fn(keys);},setRestoredProjectMessages:fn=>{projectIds=fn(projectIds);},
    fetch:()=>{writes++;throw Error('unexpected network');}};
  vm.runInNewContext(ts.transpileModule('('+effect+')',{compilerOptions:{target:ts.ScriptTarget.ES2020}}).outputText,box)();
  events.offline();assert.equal(keys.size,0);assert.equal(projectIds.size,0);
  events.online();assert.ok(keys.has('c:m'));assert.ok(projectIds.has('p'));assert.equal(writes,0);
  assert.doesNotThrow(()=>vm.runInNewContext(ts.transpileModule('('+effect+')',{compilerOptions:{target:ts.ScriptTarget.ES2020}}).outputText,{window:{}})());
});
test('H11: browser offline and an unreachable backend are distinct, neither proves rollback', async () => {
  for (const online of [false,true]) {
    const api=transport(async()=>{throw new TypeError('synthetic network failure');},{},online);
    await assert.rejects(api.fetchChatWithAuth('/chat','{}'),error=>error.kind===(online?'unreachable':'offline'));
  }
});
test('H12: a stalled response body aborts its original transport, without a retry', async () => {
  let signal,calls=0;
  const api=transport(async(_,options)=>{calls++;signal=options.signal;return {status:200,json:()=>new Promise(()=>{})};});
  const received=await api.fetchChatWithAuth('/chat','{}');
  await assert.rejects(api.readChatJson(received,10),error=>error.kind==='timeout');
  assert.equal(signal.aborted,true);assert.equal(calls,1);
});
