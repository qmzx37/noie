// Offline transport checks. Actual browser/DB contracts are recorded separately.
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),assert=require('node:assert/strict');
const ts=require(process.argv[2]),out=path.resolve(process.argv[3]);fs.mkdirSync(out,{recursive:false});
let generation=1,calls=[],reply,phase='pending_confirmation',authCalls=0;
const review={version:'place-review-v1',action_id:'a',user_id:'u',conversation_id:'c',message_id:'m',confirmation_id:'k',
  status:'pending_confirmation',state:'pending_confirmation',preview_digest:'a'.repeat(64)};
const response=(data,status=200)=>({ok:status>=200&&status<300,status,json:async()=>data});
const moduleUnderTest={exports:{}};
const code=ts.transpileModule(fs.readFileSync(path.join(__dirname,'../src/noie/placeReviewApi.ts'),'utf8'),
  {compilerOptions:{target:ts.ScriptTarget.ES2020,module:ts.ModuleKind.CommonJS}}).outputText;
vm.runInNewContext(code,{module:moduleUnderTest,exports:moduleUnderTest.exports,AbortController,setTimeout,clearTimeout,process:{env:{}},
  fetch:async(url,options)=>{calls.push({url,options});return reply(url,options);},require:id=>{
    if(id.endsWith('/runtimeEnvironment'))return require('./legacyRuntime.cjs')(async(url,options)=>{calls.push({url,options});return reply(url,options);});
    if(id.includes('authSession'))return {getAuthSessionGeneration:()=>generation};
    if(id.includes('supabaseAuth'))return {getValidAuthSession:async()=>{authCalls++;return {accessToken:'synthetic-only'};}};
    if(id==='./goalProgressApi')return {progressOrigin:value=>{if(value!=='http://127.0.0.1:54321')throw Error('origin denied');return value;}};
    throw Error('UNEXPECTED_IMPORT '+id);
  }});
const client=()=>moduleUnderTest.exports.createPlaceReviewClient(1,'http://127.0.0.1:54321');
const action=()=>({action_id:'a',user_id:'u',conversation_id:'c',message_id:'m',confirmation_id:'k',tool_name:'manage_place_memory',
  status:phase,confirmation_status:phase==='pending_confirmation'?'pending':'confirmed',place_review:{...review,state:phase,status:phase}});
const normal=async(url)=>{
  if(url.endsWith('/confirm')){phase='ready';return response(action());}
  if(url.endsWith('/execute')){phase='completed';return response({action:action()});}
  return response(action());
};
const checks={
  offsets_match_trimmed_chat_wire:async()=>{const text='  나는 독서할 때 Atlas를 좋아해.  ';const r=moduleUnderTest.exports.replacementFromInput({kind:'preference'},text,' Atlas ',' 독서 ','like');assert.equal(r.place_name,'Atlas');assert.equal(Array.from(text.trim()).slice(r.report_spans.target.start,r.report_spans.target.end).join(''),'Atlas');assert.equal(r.report_spans.statement.end,Array.from(text.trim()).length);},
  context_correction_uses_existing_context_contract:async()=>{const r=moduleUnderTest.exports.replacementFromInput({kind:'context'},'지금 도서관에 있어.','도서관','','like');assert.equal(r.report_spans,null);assert.equal(r.place_name,'도서관');},
  source_offsets_are_codepoints:async()=>{const r=moduleUnderTest.exports.replacementFromInput({kind:'visit'},'😀 Atlas에서 경험했어.','Atlas','','like');assert.equal(r.report_spans.target.start,2);assert.equal(r.report_spans.target.end,7);},
  read_context_is_GET:async()=>{reply=async()=>response({version:'place-review-v1',conversation_id:'c',message_id:'m',reports:[],actions:[]});
    await client().context({conversationId:'c',messageId:'m'});assert.equal(calls.length,1);assert.equal(calls[0].options.method,'GET');},
  wrong_source_rejected:async()=>{reply=async()=>response({version:'place-review-v1',conversation_id:'other',message_id:'m',reports:[],actions:[]});
    await assert.rejects(()=>client().context({conversationId:'c',messageId:'m'}));},
  explicit_snapshot_order:async()=>{reply=normal;await client().approve(review);assert.deepEqual(calls.map(c=>c.options.method),['GET','POST','GET','POST','GET']);
    assert.equal(JSON.parse(calls[1].options.body).preview_digest,review.preview_digest);},
  completed_is_read_only:async()=>{phase='completed';reply=normal;await client().approve(review);assert.equal(calls.length,1);assert.equal(calls[0].options.method,'GET');},
  decline_never_executes:async()=>{reply=normal;await client().decline(review);assert.equal(calls.length,2);assert.ok(calls[1].url.endsWith('/reject'));},
  changed_snapshot_never_confirms:async()=>{reply=async()=>response({...action(),place_review:{...review,preview_digest:'b'.repeat(64)}});
    await assert.rejects(()=>client().approve(review));assert.equal(calls.length,1);},
  expired_never_confirms:async()=>{reply=async()=>response({...action(),place_review:{...review,state:'expired'}});await assert.rejects(()=>client().approve(review));assert.equal(calls.length,1);},
  account_switch_before_send:async()=>{generation=2;await assert.rejects(()=>client().approve(review));assert.equal(calls.length,0);},
  account_switch_during_read:async()=>{reply=async()=>{generation=2;return response(action());};await assert.rejects(()=>client().approve(review));assert.equal(calls.length,1);},
  loss_has_no_automatic_retry:async()=>{reply=async(url)=>{if(url.endsWith('/execute')){phase='completed';throw Error('response lost');}return normal(url);};
    await assert.rejects(()=>client().approve(review));assert.equal(calls.filter(c=>c.url.endsWith('/execute')).length,1);
    const before=calls.length;await client().approve(review);assert.equal(calls.length,before+1);assert.equal(calls.filter(c=>c.url.endsWith('/execute')).length,1);},
  invalid_origin_no_auth:async()=>{await assert.rejects(()=>moduleUnderTest.exports.createPlaceReviewClient(1,'https://example.com').approve(review));assert.equal(authCalls,0);assert.equal(calls.length,0);},
};
(async()=>{const results=[];for(const [id,test] of Object.entries(checks)){generation=1;calls=[];authCalls=0;phase='pending_confirmation';
  try{await test();results.push({id,status:'PASS',requests:calls});}catch(e){results.push({id,status:'FAIL',error:String(e),requests:calls});}}
fs.writeFileSync(path.join(out,'EVIDENCE.json'),JSON.stringify({scope:'OFFLINE_MOCK_NOT_BROWSER',results},null,2));
console.log(JSON.stringify({PASS:results.filter(x=>x.status==='PASS').length,FAIL:results.filter(x=>x.status==='FAIL').length}));process.exitCode=results.some(x=>x.status!=='PASS')?1:0;})();
