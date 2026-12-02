// Offline transport contracts; no server, browser, Expo runtime or real auth calls.
const fs=require('fs'),path=require('path'),vm=require('vm'),assert=require('assert/strict'),crypto=require('crypto');
const ts=require(process.argv[2]);const out=path.resolve(process.argv[3]);
fs.mkdirSync(out,{recursive:false});
const root=path.resolve(__dirname,'..');let generation=1,calls=[],authCalls=0,reply;
const session=async()=>{authCalls++;return {accessToken:'synthetic-not-a-real-token'};};
function load(name){
  const module={exports:{}};
  const context={module,exports:module.exports,URL,setTimeout,clearTimeout,AbortController,process:{env:{}},
    fetch:async(url,options)=>{calls.push({url,options});return reply(url,options);},
    require:id=>{
      if(id.endsWith('/runtimeEnvironment'))return require('./legacyRuntime.cjs')(context.fetch);
      if(id==='expo-crypto')return {randomUUID:crypto.randomUUID,CryptoDigestAlgorithm:{SHA256:'sha256'},digestStringAsync:async(_,s)=>crypto.createHash('sha256').update(s).digest('hex')};
      if(id.includes('authSession'))return {getAuthSessionGeneration:()=>generation};
      if(id.includes('supabaseAuth'))return {getValidAuthSession:session};
      if(id==='./goalProgressApi')return load('goalProgressApi');
      throw Error('UNEXPECTED_IMPORT');
    }};
  const code=ts.transpileModule(fs.readFileSync(path.join(root,'src/noie',name+'.ts'),'utf8'),{compilerOptions:{target:ts.ScriptTarget.ES2020,module:ts.ModuleKind.CommonJS}}).outputText;
  vm.runInNewContext(code,context,{filename:name+'.js'});return module.exports;
}
const api=load('dailyConsentApi');
const a={action_id:'synthetic-action',user_id:'synthetic-owner',confirmation_id:'synthetic-confirmation',status:'pending_confirmation',confirmation_status:'pending',arguments:{summary:'Recent event',category:null},daily_confirmation:{prompt:'최근 사건을 저장할까요?',summary:'Recent event',message_id:'source-message',source_text:'Reported recent event',preview_digest:'a'.repeat(64),expires_at:'2099-01-01T00:00:00Z'}};
const response=(value,status=200)=>({ok:status>=200&&status<300,status,json:async()=>value});
const client=()=>api.createDailyConsentClient(1,'http://127.0.0.1:54321');
const checks={
  missing_origin_fail_closed:async()=>{await assert.rejects(()=>api.createDailyConsentClient(1).prepare('id',{conversationId:'c',messageId:'source-message'},'Recent event'));assert.equal(authCalls,0);assert.equal(calls.length,0);},
  production_origin_fail_closed:async()=>{await assert.rejects(()=>api.createDailyConsentClient(1,'https://example.com').prepare('id',{conversationId:'c',messageId:'source-message'},'Recent event'));assert.equal(authCalls,0);assert.equal(calls.length,0);},
  preparation_is_not_approval:async()=>{reply=async(url)=>response(url.endsWith('/account')?{user_id:a.user_id}:[a]);const r=await client().prepare('id',{conversationId:'c',messageId:'source-message'},'Recent event');assert.equal(r.action_id,a.action_id);assert.equal(calls.length,2);assert.ok(calls[1].url.endsWith('/plan'));assert.equal(JSON.parse(calls[1].options.body).plans[0].can_execute,false);},
  explicit_confirm_execute_order:async()=>{reply=async(url)=>response(url.endsWith('/execute')?{action:{...a,status:'completed'},executor_called:true}:url.endsWith('/confirm')?{...a,status:'ready',confirmation_status:'confirmed'}:a);await client().confirmAndExecute(a);assert.equal(calls.length,3);assert.ok(calls[1].url.endsWith('/confirm'));assert.ok(calls[2].url.endsWith('/execute'));assert.equal(JSON.parse(calls[1].options.body).preview_digest,a.daily_confirmation.preview_digest);},
  confirm_failure_is_not_retried:async()=>{reply=async(url)=>url.endsWith('/confirm')?response({},409):response(a);await assert.rejects(()=>client().confirmAndExecute(a));assert.equal(calls.length,2);assert.ok(!calls.some(c=>c.url.endsWith('/execute')));},
  account_switch_before_send:async()=>{generation=2;await assert.rejects(()=>client().confirmAndExecute(a));assert.equal(calls.length,0);},
  changed_review_never_executes:async()=>{reply=async()=>response({...a,daily_confirmation:{...a.daily_confirmation,preview_digest:'b'.repeat(64)}});await assert.rejects(()=>client().confirmAndExecute(a));assert.equal(calls.length,1);},
  decline_never_executes:async()=>{reply=async()=>response(a);await client().decline(a);assert.equal(calls.length,2);assert.ok(calls[1].url.endsWith('/reject'));},
  completed_receipt_is_read_only:async()=>{reply=async()=>response({...a,status:'completed',confirmation_status:'confirmed'});const r=await client().confirmAndExecute(a);assert.equal(r.executor_called,false);assert.equal(calls.length,1);assert.equal(calls[0].options.method,'GET');},
  transport_error_has_no_automatic_replay:async()=>{reply=async()=>{throw Error('synthetic transport failure');};await assert.rejects(()=>client().prepare('id',{conversationId:'c',messageId:'source-message'},'Recent event'));assert.equal(calls.length,1);},
};
(async()=>{const rows=[];for(const [name,test] of Object.entries(checks)){generation=1;calls=[];authCalls=0;try{await test();rows.push({case_id:name,status:'PASS'});}catch(e){rows.push({case_id:name,status:'FAIL',error:String(e)});}}
const result={scope:'OFFLINE_CLIENT_MOCK_NOT_UI',cases:rows,counts:{PASS:rows.filter(x=>x.status==='PASS').length,FAIL:rows.filter(x=>x.status==='FAIL').length},real_network_calls:0};
fs.writeFileSync(path.join(out,'result.json'),JSON.stringify(result,null,2),{flag:'wx'});console.log(JSON.stringify(result.counts));process.exitCode=result.counts.FAIL?1:0;})();
