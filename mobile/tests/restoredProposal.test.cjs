const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),assert=require('node:assert/strict'),crypto=require('node:crypto');
const ts=require('typescript');
const root=path.resolve(process.env.NOIE_CLIENT_SUBJECT||path.resolve(__dirname,'..')),out=path.resolve(process.env.NOIE_C_TEST_OUTPUT||'');
const fixture=process.env.NOIE_RESTORE_FIXTURE;
if(!fixture||!process.env.NOIE_C_TEST_OUTPUT)throw Error('ISOLATED_OUTPUT_AND_PRIOR_FIXTURE_REQUIRED');
const fixtureBytes=fs.readFileSync(path.join(fixture,'summary.json'));
assert.equal(crypto.createHash('sha256').update(fixtureBytes).digest('hex'),process.env.NOIE_RESTORE_FIXTURE_SHA256,'FROZEN_RAM_FIXTURE_CHANGED');
const backend=JSON.parse(fixtureBytes.toString('utf8'));
const get=id=>backend.cases.find(c=>c.id.startsWith(id)).observations;
const comp=get('test_M01'),short=get('test_M02'),plain=get('test_M03'),report=get('test_M04');
const formatBytes=fs.readFileSync(process.env.NOIE_HISTORICAL_FORMAT);
assert.equal(crypto.createHash('sha256').update(formatBytes).digest('hex'),process.env.NOIE_HISTORICAL_FORMAT_SHA256);
const format=JSON.parse(formatBytes),generations=format.generations;
const historical=generations.find(g=>g.ref==='a153223^');
assert.ok(historical&&historical.cases.COMP01.dailyBackendSource&&!historical.cases.COMP01.proposalView);
assert.equal(historical.expression,generations.find(g=>g.ref==='d9c789e').expression,'HISTORICAL_STORAGE_FORMAT_CHANGED');
const blocked=()=>{throw Error('NETWORK_FORBIDDEN');};
require('node:net').Socket.prototype.connect=blocked;require('node:tls').connect=blocked;global.fetch=blocked;
const rows=[],observations={},loaded=[];
const clone=x=>JSON.parse(JSON.stringify(x));
const requested=new Set((process.env.NOIE_RESTORE_CASES||'').split(',').filter(Boolean));
const legacyNotice='이전 제안의 출처를 확인할 수 없어 표시를 보류했어요.';
function legacySessions(){
 function frozen(suffix){const item=format.sources.find(s=>s.path.replaceAll('\\','/').endsWith(suffix));assert.ok(item,suffix);const bytes=fs.readFileSync(item.path);assert.equal(crypto.createHash('sha256').update(bytes).digest('hex'),item.sha256);return bytes.toString('utf8');}
 const source=frozen('/comp01_client.cjs'),old=JSON.parse(frozen('/noie-c-behavior-comp01-reentry-20261124-1/backend-once/summary.json'));
 assert.equal(old.status,'PASS');
 const oldShort=JSON.parse(frozen('/test_SM08_supported_short_suggest_preserved.json')).observations.response;
 const tree=ts.createSourceFile('legacy.cjs',source,ts.ScriptTarget.Latest,true,ts.ScriptKind.JS);let stored;
 (function visit(n){if(ts.isVariableDeclaration(n)&&n.name.getText(tree)==='oldSession')stored=n.initializer.getText(tree);ts.forEachChild(n,visit);})(tree);assert.ok(stored);
 function build(data){return clone(runExpression(stored,{original:data,b:{...old.observations,conversation_id:data.conversation_id,input:data.analysis.input}}));}
 return {comp:build(old.observations.seed.body),short:build(oldShort)};
}
const app=fs.readFileSync(path.join(root,'App.tsx'),'utf8');
loaded.push({path:path.join(root,'App.tsx'),sha256:crypto.createHash('sha256').update(app).digest('hex')});
const ast=ts.createSourceFile('App.tsx',app,ts.ScriptTarget.Latest,true,ts.ScriptKind.TSX);
function expression(name){let value;(function visit(n){if(ts.isVariableDeclaration(n)&&n.name.getText(ast)===name)value=n.initializer.getText(ast);ts.forEachChild(n,visit);})(ast);assert.ok(value,name);return value;}
function runExpression(value,box){const js=ts.transpileModule('this.result=('+value+');',{compilerOptions:{target:ts.ScriptTarget.ES2020}}).outputText;vm.runInNewContext(js,box);return box.result;}
let messageConstructor,effect;
(function visit(n){if(ts.isObjectLiteralExpression(n)&&n.properties.some(p=>ts.isPropertyAssignment(p)&&p.name.getText(ast)==='dailyBackendSource'))messageConstructor=n.getText(ast);
  if(ts.isCallExpression(n)&&n.expression.getText(ast)==='useEffect'&&n.arguments[0]?.getText(ast).includes('readRestoredProposals'))effect=n.arguments[0].getText(ast);ts.forEachChild(n,visit);})(ast);
assert.ok(messageConstructor&&effect);
messageConstructor=historical.expression;
assert.ok(app.includes('activeSession={visibleChatSession}'),'ACTUAL_APP_RENDER_WIRING');
function environment(){
 const modules=new Map(),calls=[],events=[],disk=new Map(),storageWrites=[];let generation=1,lookup;
 const react={createElement:(type,props,...children)=>({type,props:props||{},children:children.flat(Infinity)}),Fragment:'Fragment'};
 function load(relative){let file=path.resolve(root,relative);if(!path.extname(file))file=['.ts','.tsx'].map(ext=>file+ext).find(fs.existsSync);assert.ok(file.startsWith(path.resolve(root)+path.sep));if(modules.has(file))return modules.get(file).exports;
  const source=fs.readFileSync(file,'utf8');loaded.push({path:file,sha256:crypto.createHash('sha256').update(source).digest('hex')});
  const js=ts.transpileModule(source,{fileName:file,reportDiagnostics:true,compilerOptions:{target:ts.ScriptTarget.ES2020,module:ts.ModuleKind.CommonJS,jsx:ts.JsxEmit.React,esModuleInterop:true}});assert.equal(js.diagnostics.length,0);
  const module={exports:{}};modules.set(file,module);
  function req(id){if(id==='react')return react;if(id==='react-native')return {View:'View',Text:'Text',ScrollView:'ScrollView',TextInput:'TextInput',TouchableOpacity:'TouchableOpacity',ActivityIndicator:'ActivityIndicator',StyleSheet:{create:x=>x},Platform:{OS:'web'}};
   if(id==='expo-constants')return require('./legacyManifest.cjs');
   if(id.endsWith('integrationConfig'))return require('../integrationConfig.js');
   if(id==='@react-native-async-storage/async-storage')return {getItem:async key=>disk.get(key)??null,setItem:async(key,value)=>{storageWrites.push(key);disk.set(key,value);},removeItem:async key=>{storageWrites.push(key);disk.delete(key);}};
   if(id.endsWith('ProjectFeature'))return {ProjectSidebarList:()=>null};if(id.endsWith('appConstants'))return {API_BASE_URL:'http://synthetic.invalid'};
   if(id==='expo-crypto')return {randomUUID:()=>comp.request_id};
   if(id.endsWith('/authSession')||id==='./authSession')return {getAuthSessionGeneration:()=>generation,getAuthSessionRevision:()=>1,loadAuthSession:async()=>({accessToken:'synthetic'}),clearAuthSession:async()=>{throw Error('UNEXPECTED_AUTH_WRITE');}};
   if(id.endsWith('/supabaseAuth')||id==='./supabaseAuth')return {getValidAuthSession:async()=>({accessToken:'synthetic'}),LOGIN_REQUIRED_MESSAGE:'login',refreshAuthSession:async()=>{throw Error('UNEXPECTED_REFRESH');}};
   if(!id.startsWith('.'))throw Error(id);return load(path.relative(root,path.resolve(path.dirname(file),id)));}
  async function fetch(url,options={}){assert.ok(url.startsWith('http://synthetic.invalid/'));calls.push({url,method:options.method||'GET',body:options.body});
   if(url.includes('/recommendations/display?'))return lookup(url);
   assert.equal(url,'http://synthetic.invalid/chat');const body=JSON.parse(options.body);assert.equal(body.request_id,comp.request_id);
   return response(comp.replay);}
  vm.runInNewContext(js.outputText,{module,exports:module.exports,require:req,Date,URL,AbortController,setTimeout,clearTimeout,fetch,console,process:{env:{}}},{filename:file});return module.exports;
 }
 const helper=load('src/noie/restoredProposal.ts'),view=load('src/noie/proposalView.ts'),ui=load('src/features/chat/ChatFeature.tsx');
 function message(data){return clone(runExpression(messageConstructor,{chatData:data,analysis:data.analysis,assistantReply:data.reply,assistantMessageId:'assistant',proposalViewForReply:view.proposalViewForReply,
  resolvedTraceCandidate:undefined,dailyTraceStatus:undefined,dailyTraceNotice:undefined,routedMemoryPolicy:{type:'none'},routingResult:{route:'none'},trimmedText:'',isDreamOrGoalType:()=>false,
  getDreamSavePromptKind:()=>{throw Error('UNRELATED');},message:{createdAt:'2026-11-24T00:00:00Z'}}));}
 async function restore(data,persisted){const keys=load('src/constants/storageKeys.ts').STORAGE_KEYS,state={};
  const session=persisted?clone(persisted):{id:'session',title:'COMP01',backendConversationId:data.conversation_id,messages:[message(data)],createdAt:'2026-11-24',updatedAt:'2026-11-24'};
  const store=load('src/noie/accountStorage.ts').createAccountStorage('noie_u_'+'a'.repeat(64));
  await store.saveJsonValue(keys.sessions,[session]);await store.saveStringValue(keys.currentChatId,session.id);
  const box={Date,console:{log:()=>{}},STORAGE_KEYS:keys,loadStringValue:store.loadStringValue,saveJsonValue:async()=>{throw Error('UNEXPECTED_STORAGE_WRITE');},
   normalizeDailyTraces:x=>x,repairRoutineTitlesFromOriginalText:x=>x,normalizeDailyLongRecords:x=>x,createEmptySession:()=>{throw Error('EMPTY');},createId:()=>'',restoredProposalKeys:helper.restoredProposalKeys};
  for(const name of ['Sessions','ActiveSessionId','DailyTraces','DailyLongRecords','DreamTorchId','Projects','ProjectMessages','IsHydrated','RestoredSources'])box['set'+name]=value=>{state[name]=value;};
  await runExpression(expression('loadSavedData'),box)();return {session:state.Sessions[0],keys:state.RestoredSources,views:{sessionId:'',values:{}},visit:{},stored_json:await store.loadStringValue(keys.sessions),readCache:()=>store.loadStringValue(keys.sessions),seedStorageWrites:storageWrites.length};}
 function render(session){function expand(n){if(!n||typeof n!=='object')return n;if(typeof n.type==='function')return expand(n.type({...n.props,children:n.children}));return {...n,children:n.children.map(expand)};}
  const event=name=>()=>events.push(name);const tree=expand(react.createElement(ui.ChatScreen,{activeSession:session,inputText:'',isHydrated:true,isSending:false,scrollViewRef:{current:null},savingDailyTraceMessageIds:[],displayHelpers:{},
   onChangeInputText:event('input'),onSendMessage:event('send'),onScheduleAction:event('schedule'),onToggleAdminView:event('admin'),onToggleSaveDecisionView:event('debug'),onConfirmDailyTrace:event('daily'),onDismissDailyTrace:event('dismiss'),onContentSizeChange:event('layout')}));
  const nodes=n=>!n||typeof n!=='object'?[]:[n,...n.children.flatMap(nodes)];return nodes(tree).filter(n=>n.type==='Text').map(n=>n.children.filter(x=>typeof x==='string').join('')).join('|');}
 const text=s=>render(runExpression(expression('visibleChatSession'),{projectRestoredSession:helper.projectRestoredSession,activeSession:s.session,restoredSources:s.keys,restoredViews:s.views,restoredVisit:s.visit}));
 function refresh(s){let resolve;const done=new Promise(r=>resolve=r);const box={isHydrated:true,activeSession:s.session,restoredSources:s.keys,createProposalDisplayReader:load('src/noie/proposalDisplayApi.ts').createProposalDisplayReader,
  getAuthSessionGeneration:()=>generation,restoredVisit:s.visit,readRestoredProposals:helper.readRestoredProposals,setRestoredViews:value=>{s.views=value;resolve();}};
  const cleanup=runExpression(effect,box)();return {done,cleanup};}
 return {load,message,restore,text,refresh,helper,calls,events,storageWrites,setLookup:fn=>lookup=fn,changeAccount:()=>generation++};
}
function response(r){return {ok:r.status===200,status:r.status,json:async()=>clone(r.body)};}
async function check(id,fn){if(requested.size&&!requested.has(id))return;try{await fn();rows.push({id,status:'PASS'});}catch(error){rows.push({id,status:'FAIL',error:String(error.stack)});}}
(async()=>{
 await check('L01_original_IDless_COMP01_notice_only',async()=>{
  const raw=legacySessions().comp,e=environment(),s=await e.restore(null,raw),before=JSON.stringify(s.session),body=raw.messages.find(m=>m.role==='assistant').reply;
  const first=e.text(s);observations.legacy_COMP01={first,body,stored_json:s.stored_json};assert.ok(first.includes(legacyNotice));assert.ok(!first.includes(body));
  await e.refresh(s).done;assert.ok(e.text(s).includes(legacyNotice));assert.ok(!e.text(s).includes(body));assert.equal(e.calls.length,0);assert.equal(e.events.length,0);assert.equal(e.storageWrites.length,s.seedStorageWrites);assert.equal(await s.readCache(),s.stored_json);assert.equal(JSON.stringify(s.session),before);
  observations.legacy_COMP01={...observations.legacy_COMP01,after:e.text(s),cache_after:await s.readCache(),network_requests:0,automatic_execution:0,storage_delta:0};
 });
 await check('L02_legacy_short_same_marker_notice_only',async()=>{
  const original=legacySessions(),raw=original.short;assert.deepEqual(raw.messages[1].proposalView,original.comp.messages[1].proposalView);
  const e=environment(),s=await e.restore(null,raw),body=raw.messages[1].reply,first=e.text(s);observations.legacy_short={first,body};assert.ok(first.includes(legacyNotice));assert.ok(!first.includes(body));
  await e.refresh(s).done;assert.equal(e.calls.length,0);assert.equal(e.events.length,0);assert.equal(e.storageWrites.length,s.seedStorageWrites);assert.equal(await s.readCache(),s.stored_json);
  observations.legacy_short={...observations.legacy_short,after:e.text(s),network_requests:0,automatic_execution:0,cache_unchanged:true};
 });
 await check('L03_unmarked_plain_report_and_old_chat_unchanged',async()=>{
  observations.legacy_normal=[];
  for(const data of [plain.seed,report.seed,comp.seed]){const e=environment(),m=e.message(data);delete m.dailyBackendSource;delete m.proposalView;
   const raw={id:'unmarked',title:'legacy',messages:[m]},s=await e.restore(null,raw),first=e.text(s);assert.ok(first.includes(data.reply));assert.ok(!first.includes(legacyNotice));
   await e.refresh(s).done;assert.equal(e.calls.length,0);assert.equal(e.events.length,0);assert.equal(e.storageWrites.length,s.seedStorageWrites);assert.equal(await s.readCache(),s.stored_json);observations.legacy_normal.push({reply:data.reply,display:first,network_requests:0});}
 });
 await check('L04_new_response_is_not_legacy_restore',async()=>{
  const raw=legacySessions().comp,e=environment(),s=await e.restore(null,raw),fresh={...clone(raw.messages[1]),id:'new-assistant'};
  s.session.messages.push(fresh);const newOnly={...s,session:{...s.session,messages:[fresh]}};assert.ok(e.text(newOnly).includes(fresh.reply));assert.ok(!e.text(newOnly).includes(legacyNotice));
  const empty={...s,keys:new Set(),session:{...s.session,messages:[clone(raw.messages[1])]}};assert.ok(e.text(empty).includes(fresh.reply));assert.ok(!e.text(empty).includes(legacyNotice));
  await e.refresh(s).done;assert.equal(e.calls.length,0);assert.equal(e.events.length,0);observations.new_response={display:e.text(newOnly),same_body_and_time:true,new_local_id:fresh.id,network_requests:0};
 });
 await check('L05_invalid_marker_is_not_legacy_policy',async()=>{
  for(const marker of [undefined,{content_role:'proposal'},{...legacySessions().comp.messages[1].proposalView,execution_authority:'execute'}]){
   const raw=legacySessions().comp;raw.messages[1].proposalView=marker;const e=environment(),s=await e.restore(null,raw);assert.ok(e.text(s).includes(raw.messages[1].reply));assert.ok(!e.text(s).includes(legacyNotice));await e.refresh(s).done;assert.equal(e.calls.length,0);assert.equal(await s.readCache(),s.stored_json);}
 });
 await check('L06_missing_or_blank_source_id_no_lookup',async()=>{
  for(const source of [{conversationId:'synthetic'}, {conversationId:'synthetic',messageId:''}, {conversationId:'synthetic',messageId:'   '}]){
   const raw=legacySessions().comp;raw.messages[1].dailyBackendSource=source;const e=environment(),s=await e.restore(null,raw);assert.ok(e.text(s).includes(legacyNotice));assert.ok(!e.text(s).includes(raw.messages[1].reply));await e.refresh(s).done;assert.equal(e.calls.length,0);assert.equal(e.events.length,0);assert.equal(await s.readCache(),s.stored_json);}
 });
 await check('L07_projection_preserves_source_time_and_order',async()=>{
  const raw=legacySessions().comp,e=environment(),s=await e.restore(null,raw),before=JSON.stringify(s.session);
  for(let i=0;i<3;i++){assert.ok(e.text(s).includes(legacyNotice));await e.refresh(s).done;assert.equal(JSON.stringify(s.session),before);assert.equal(await s.readCache(),s.stored_json);}
  assert.equal(e.calls.length,0);assert.equal(e.events.length,0);assert.equal(e.storageWrites.length,s.seedStorageWrites);
  const other={...s,session:{...s.session,id:'new-session'}};assert.ok(!e.text(other).includes(legacyNotice));assert.ok(e.text(other).includes(raw.messages[1].reply));observations.projection={raw_unchanged:true,cache_unchanged:true,network_requests:0,storage_delta:0};
 });
 await check('L08_valid_marker_with_source_uses_existing_server_policy',async()=>{
  observations.bound_marker=[];
  for(const fixture of [comp,short]){const e=environment(),m=e.message(fixture.seed);m.proposalView=legacySessions().comp.messages[1].proposalView;
   const raw={id:'bound-marker',title:'bound',messages:[m]},s=await e.restore(null,raw),first=e.text(s);assert.ok(!first.includes(legacyNotice));assert.ok(!first.includes(fixture.seed.reply));
   e.setLookup(async()=>response(fixture.lookups[0]));await e.refresh(s).done;const after=e.text(s);assert.equal(e.calls.length,1);assert.equal(e.events.length,0);assert.equal(e.storageWrites.length,s.seedStorageWrites);assert.equal(await s.readCache(),s.stored_json);
   if(fixture.lookups[0].body.state==='restricted'){assert.ok(after.includes('현재 표시할 수 없는'));assert.ok(!after.includes(fixture.candidate));}else assert.ok(after.includes(fixture.seed.reply));
   observations.bound_marker.push({state:fixture.lookups[0].body.state,first,after,get_requests:e.calls.length});}
 });
 await check('C01_bound_COMP01_first_render_server_restricted_and_409',async()=>{
  const e=environment(),s=await e.restore(comp.seed),before=JSON.stringify(s.session);const initial=e.text(s);assert.ok(!initial.includes(comp.candidate));assert.ok(initial.includes('확인'));
  let release;const gate=new Promise(r=>release=r);e.setLookup(async()=>{await gate;return response(comp.lookups[0]);});const pending=e.refresh(s);await Promise.resolve();assert.ok(!e.text(s).includes(comp.candidate));release();await pending.done;
  const restricted=e.text(s);assert.ok(restricted.includes('현재 표시할 수 없는'));assert.ok(!restricted.includes(comp.candidate));assert.equal(JSON.stringify(s.session),before);
  assert.equal(await s.readCache(),s.stored_json);
  const api=e.load('src/noie/noieApi.ts'),errors=e.load('src/noie/scheduleCompletionError.ts');let state=s.session;
  const box={Date,inputText:comp.input,isSending:false,activeSession:state,createId:k=>k+'-new',updateSession:(id,fn)=>state=fn(state),setInputText:()=>{},setIsSending:()=>{},setScreenMode:()=>{},scrollToBottom:()=>{},
   findFutureOneTimeScheduleRoute:()=>null,scheduleTurn:e.load('src/noie/scheduleChat.ts').scheduleTurn,requestChatReply:(text,messages,options)=>api.requestChatReply(text,[],options),ChatPermissionError:api.ChatPermissionError,ScheduleCompletionError:errors.ScheduleCompletionError};
  await runExpression(expression('sendMessage'),box)();s.session=state;const after=e.text(s);assert.ok(!after.includes(comp.candidate));assert.ok(after.includes('백엔드 서버'));assert.equal(e.calls.filter(c=>c.method==='POST').length,1);assert.equal(e.calls.filter(c=>c.method==='GET').length,1);assert.equal(e.events.length,0);
  assert.equal(e.storageWrites.length,s.seedStorageWrites);
  assert.equal(await s.readCache(),s.stored_json);
  observations.COMP01={serialized_source:s.session.messages[0].dailyBackendSource,stored_json:s.stored_json,cache_after409:await s.readCache(),initial,restricted,after409:after,calls:e.calls,render_writes:0,explicit_user_replay:1,automatic_replays:0};
 });
 await check('C02_allowed_short_preserved_after_read',async()=>{const e=environment(),s=await e.restore(short.seed);e.setLookup(async()=>response(short.lookups[0]));await e.refresh(s).done;assert.ok(e.text(s).includes('개발해볼까요?'));assert.ok(e.text(s).includes('제안 · 활동 완료의 근거가 아니에요'));observations.short={text:e.text(s),calls:e.calls.length};});
 await check('C03_markerless_plain_and_owned_report_verified',async()=>{observations.normal=[];for(const fixture of [plain,report]){const data=fixture.seed,e=environment(),s=await e.restore(data),before=JSON.stringify(s.session);assert.ok(!e.text(s).includes(data.reply));e.setLookup(async()=>response(fixture.lookups[0]));await e.refresh(s).done;assert.ok(e.text(s).includes(data.reply));assert.ok(!e.text(s).includes('활동 완료의 근거가 아니에요'));assert.equal(e.calls.length,1);assert.equal(JSON.stringify(s.session),before);assert.equal(e.storageWrites.length,s.seedStorageWrites);observations.normal.push({kind:fixture.kind,text:e.text(s),calls:e.calls.length});}});
 await check('C04_lookup_failure_distinct_from_restriction',async()=>{const e=environment(),s=await e.restore(comp.seed);e.setLookup(async()=>response({status:500,body:{detail:'synthetic'}}));await e.refresh(s).done;const text=e.text(s);assert.ok(text.includes('확인하지 못했어요'));assert.ok(!text.includes('현재 표시할 수 없는'));assert.ok(!text.includes(comp.candidate));observations.failure=text;});
 await check('C05_duplicate_source_deduplicated',async()=>{const e=environment(),s=await e.restore(short.seed);s.session.messages.push({...s.session.messages[0],id:'copy'});e.setLookup(async()=>response(short.lookups[0]));await e.refresh(s).done;assert.equal(e.calls.length,1);});
 await check('C06_no_ID_legacy_excluded_not_repaired',async()=>{const e=environment(),s=await e.restore(comp.seed);delete s.session.messages[0].dailyBackendSource;s.keys=e.helper.restoredProposalKeys([s.session]);assert.ok(e.text(s).includes(comp.candidate));observations.legacy={scope:'EXCLUDED_HOLD',old_body_still_visible:true};});
 await check('C07_account_switch_rejects_late_read',async()=>{const e=environment(),s=await e.restore(short.seed);let release;const gate=new Promise(r=>release=r);e.setLookup(async()=>{await gate;return response(short.lookups[0]);});const p=e.refresh(s);await Promise.resolve();e.changeAccount();release();await p.done;assert.ok(!e.text(s).includes('개발해볼까요?'));});
 await check('R01_A_B_A_first_render_rejects_previous_visit',async()=>{
  const e=environment(),s=await e.restore(short.seed),a=s.session;
  e.setLookup(async()=>response(short.lookups[0]));await e.refresh(s).done;
  assert.ok(e.text(s).includes('개발해볼까요?'));
  let release;const gate=new Promise(r=>release=r);
  e.setLookup(async()=>{await gate;return response(short.lookups[0]);});
  s.session={...a,id:'session-B'};s.visit={};const pending=e.refresh(s);
  try {
   assert.ok(!e.text(s).includes('개발해볼까요?'));
   s.session=a;s.visit={};const firstReturn=e.text(s);
   observations.return_visit={display:firstReturn,old_allowed_body_visible:firstReturn.includes('개발해볼까요?')};
   assert.ok(!firstReturn.includes('개발해볼까요?'),'Previous A visit result must not authorize the first render of A2');
  } finally {pending.cleanup();release();for(let i=0;i<20;i++)await Promise.resolve();}
 });
 await check('R02_late_result_before_effect_cleanup_not_authoritative',async()=>{
  const e=environment(),s=await e.restore(short.seed),a=s.session;
  let release;const gate=new Promise(r=>release=r);
  e.setLookup(async()=>{await gate;return response(short.lookups[0]);});
  const old=e.refresh(s);
  s.session={...a,id:'session-B'};s.visit={};
  s.session=a;s.visit={}; // Old effect has not been cleaned up yet.
  release();await old.done;
  const text=e.text(s);observations.late_before_cleanup=text;
  assert.ok(!text.includes('개발해볼까요?'),'Late A1 response must not authorize A2 even before cleanup');
 });
 await check('R03_cancelled_session_result_is_not_applied',async()=>{
  const e=environment(),s=await e.restore(short.seed);let release;const gate=new Promise(r=>release=r);
  e.setLookup(async()=>{await gate;return response(short.lookups[0]);});
  const old=e.refresh(s);old.cleanup();s.session={...s.session,id:'new-session'};s.visit={};
  const before=JSON.stringify(s.views);release();for(let i=0;i<25;i++)await Promise.resolve();
  assert.equal(JSON.stringify(s.views),before);assert.ok(!e.text(s).includes('개발해볼까요?'));
 });
 await check('R04_many_messages_query_each_source_once',async()=>{
  const e=environment(),s=await e.restore(short.seed),other=e.message(comp.seed);
  s.session.messages.push({...s.session.messages[0],id:'short-copy'},other,{...other,id:'comp-copy'});
  s.keys=e.helper.restoredProposalKeys([s.session]);
  e.setLookup(async url=>response(url.includes(comp.seed.user_message_id)?comp.lookups[0]:short.lookups[0]));
  await e.refresh(s).done;assert.equal(e.calls.length,2);assert.equal(new Set(e.calls.map(c=>c.url)).size,2);
  assert.ok(e.text(s).includes('개발해볼까요?'));assert.ok(!e.text(s).includes(comp.candidate));
  observations.multiple_sources={messages:s.session.messages.length,get_calls:e.calls.length};
 });
 await check('M10_markerless_serialization_and_ambiguous_lookup',async()=>{
  const e=environment(),s=await e.restore(comp.seed);assert.ok(s.session.messages[0].dailyBackendSource);assert.ok(!s.session.messages[0].proposalView);assert.equal(s.keys.size,1);
  const ambiguous=get('test_M06').lookups[0];e.setLookup(async()=>response(ambiguous));await e.refresh(s).done;assert.ok(e.text(s).includes('확인하지 못했어요'));assert.ok(!e.text(s).includes(comp.candidate));assert.equal(e.calls.filter(c=>c.method!=='GET').length,0);
  observations.historical={commit:historical.commit,app_blob:historical.app_blob,stored_json:s.stored_json,marker_absent:true,source_present:true};
 });
 if(requested.size)assert.deepEqual(new Set(rows.map(r=>r.id)),requested,'UNKNOWN_OR_MISSING_SELECTED_CASE');
 const result={cases:rows,observations,loaded_sources:loaded,counts:{PASS:rows.filter(r=>r.status==='PASS').length,FAIL:rows.filter(r=>r.status==='FAIL').length},
  limits:['Exact d9c789e/a153223-parent message object, current JSON storage/restore, effect closure, API and component tree; not full React App mount/browser','Recorded actual RAM ASGI responses; no second Backend run','Unrelated empty Daily normalization ports mocked; auth synthetic; replay UUID test-fixed'],backend_source:path.join(fixture,'summary.json'),backend_sha256:process.env.NOIE_RESTORE_FIXTURE_SHA256,historical_format_sha256:process.env.NOIE_HISTORICAL_FORMAT_SHA256};
 fs.writeFileSync(path.join(out,'results',process.env.NOIE_CLIENT_RESULT||'client-initial.json'),JSON.stringify(result,null,2),{flag:'wx'});console.log(JSON.stringify(result.counts));process.exitCode=result.counts.FAIL?1:0;
})().catch(error=>{fs.writeFileSync(path.join(out,'client-fatal.json'),JSON.stringify({error:String(error.stack)}),{flag:'wx'});process.exitCode=1;});
