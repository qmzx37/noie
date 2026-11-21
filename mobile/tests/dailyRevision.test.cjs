// Existing TypeScript VM/hook-test approach; real component callbacks + client.
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),assert=require('node:assert/strict'),crypto=require('node:crypto');
const {spawn}=require('node:child_process'),readline=require('node:readline');
const ts=require('typescript'),root=path.resolve(__dirname,'..'),out=path.resolve(process.env.NOIE_C_TEST_OUTPUT||'');
if(!process.env.NOIE_C_TEST_OUTPUT||!fs.statSync(path.join(out,'results')).isDirectory())throw Error('OUTPUT_REQUIRED');
let blocked=0;const deny=()=>{blocked++;throw Error('REAL_NETWORK_FORBIDDEN');};
require('node:net').Socket.prototype.connect=deny;require('node:tls').connect=deny;global.fetch=deny;
const uid='00000000-0000-4000-8000-000000000001',did='00000000-0000-4000-8000-000000000002';
const row=()=>({id:did,user_id:uid,summary:'운동 2시간',category:'activity',created_at:'2026-11-21T01:00:00Z',revision_id:null,revision_sequence:0,revision_digest:'a'.repeat(64),revision_state:'active'});
const copy=v=>JSON.parse(JSON.stringify(v)),response=(body,status=200)=>({ok:status>=200&&status<300,status,json:async()=>copy(body)});
const tick=()=>new Promise(setImmediate),defer=()=>{let resolve;const promise=new Promise(r=>resolve=r);return {promise,resolve};};
function environment({origin='http://127.0.0.1:19443',transport,owner=uid}={}){
  let generation=1,cursor=0,context='',mounted=true;const slots=new Map(),effects=[],listeners=new Set(),states=new Set(),modules=new Map(),calls=[],tasks=new Set();
  const model={rows:[row()],actions:new Map()};let uuid=0;
  const hook=init=>{const key=context+':'+cursor++;if(!slots.has(key))slots.set(key,init());return [key,slots.get(key)];};
  const react={createElement:(type,props,...children)=>({type,props:props||{},children:children.flat(Infinity)}),Fragment:'Fragment',
    useState:init=>{const [key,value]=hook(()=>typeof init==='function'?init():init);return [value,next=>slots.set(key,typeof next==='function'?next(slots.get(key)):next)];},
    useRef:init=>hook(()=>({current:init}))[1],
    useEffect:(fn,deps)=>{const [,state]=hook(()=>({deps:null,cleanup:null}));if(!state.deps||deps.some((x,i)=>x!==state.deps[i]))effects.push(()=>{state.cleanup?.();state.cleanup=fn();state.deps=deps;});}};
  function mock(url,options){
    const p=new URL(url).pathname,body=options.body?JSON.parse(options.body):null;
    const wire=a=>({...a,arguments:null,daily_revision_review:null});
    if(p==='/account')return response({user_id:owner});
    if(p.endsWith('/daily-life-events'))return response(model.rows);
    if(p.startsWith('/daily-life-events/'))return response(model.rows[0]||{},model.rows.length?200:404);
    if(p.endsWith('/plan')){const plan=body.plans[0];assert.equal(plan.status,'pending_confirmation');assert.equal(plan.requires_confirmation,true);const a={...plan,user_id:body.user_id,status:'pending_confirmation',confirmation_id:'00000000-0000-4000-8000-000000000010',daily_revision_review:{...plan.arguments,preview_digest:'c'.repeat(64),expires_at:'2099-01-01T00:00:00Z'}};model.actions.set(a.action_id,a);return response([{...wire(a),daily_revision_review:a.daily_revision_review}],201);}
    const id=p.split('/')[3],a=model.actions.get(id);if(!a)return response({},404);
    if(p.endsWith('/confirm')){assert.equal(body.preview_digest,a.daily_revision_review.preview_digest);a.status='ready';a.confirmation_status='confirmed';return response(wire(a));}
    if(p.endsWith('/reject')){a.status='rejected';a.confirmation_status='rejected';return response(wire(a));}
    if(p.endsWith('/execute')){if(a.status!=='completed'){a.status=model.finalizeFailure?'failed':'completed';if(a.arguments.operation==='withdraw')model.rows=[];else model.rows=[{...model.rows[0],summary:a.arguments.summary,revision_id:'00000000-0000-4000-8000-000000000020',revision_sequence:1,revision_digest:'b'.repeat(64)}];}return response({action:wire(a),fenced:false});}
    return response(wire(a));
  }
  function load(relative){
    const file=path.resolve(root,relative);if(!file.startsWith(root+path.sep))throw Error('OUTSIDE_SOURCE');if(modules.has(file))return modules.get(file).exports;
    const module={exports:{}};modules.set(file,module);
    const output=ts.transpileModule(fs.readFileSync(file,'utf8'),{compilerOptions:{jsx:ts.JsxEmit.React,target:ts.ScriptTarget.ES2020,module:ts.ModuleKind.CommonJS,esModuleInterop:true},reportDiagnostics:true});assert.equal(output.diagnostics.length,0);
    const auth={getAuthSessionGeneration:()=>generation,subscribeAuthSession:fn=>{listeners.add(fn);return ()=>listeners.delete(fn);}};
    const req=id=>{
      if(id==='react')return react;
      if(id==='react-native')return {View:'View',Text:'Text',TextInput:'TextInput',TouchableOpacity:'TouchableOpacity',StyleSheet:{create:x=>x},AppState:{addEventListener:(_,fn)=>{states.add(fn);return {remove:()=>states.delete(fn)};}}};
      if(id==='expo-crypto')return {randomUUID:crypto.randomUUID,CryptoDigestAlgorithm:{SHA256:'sha256'},digestStringAsync:async(_,s)=>crypto.createHash('sha256').update(s).digest('hex')};
      if(id.endsWith('/authSession'))return auth;
      if(id.endsWith('/supabaseAuth'))return {getValidAuthSession:async()=>({accessToken:'SYNTHETIC_ONLY'})};
      if(!id.startsWith('.'))throw Error('UNEXPECTED_DEPENDENCY:'+id);
      return load(path.relative(root,path.resolve(path.dirname(file),id+'.ts')));
    };
    vm.runInNewContext(output.outputText,{module,exports:module.exports,require:req,URL,AbortController,setTimeout,clearTimeout,
      process:{env:{EXPO_PUBLIC_DAILY_API_ORIGIN:origin}},console,fetch:(url,options)=>{calls.push({url,method:options.method,body:options.body?JSON.parse(options.body):undefined});const task=Promise.resolve().then(()=>transport?transport(url,options,model):mock(url,options));tasks.add(task);task.then(()=>tasks.delete(task),()=>tasks.delete(task));return task;}}, {filename:file});return module.exports;
  }
  const api=load('src/noie/dailyRevisionApi.ts'),component=()=>load('src/features/traces/DailyRevisionRecords.tsx').DailyRevisionRecords;
  function expand(node,key){if(!node||typeof node!=='object')return node;if(typeof node.type==='function'){const before=[context,cursor];context=key;cursor=0;const value=node.type({...node.props,children:node.children});[context,cursor]=before;return expand(value,key+'/render');}return {...node,children:node.children.map((n,i)=>expand(n,key+'/'+i))};}
  let date='2026-11-21';
  function render(){if(!mounted)return null;const tree=expand(react.createElement(component(),{selectedDate:date}),'root');effects.splice(0).forEach(fn=>fn());return tree;}
  const nodes=n=>!n||typeof n!=='object'?[]:[n,...n.children.flatMap(nodes)];
  const text=()=>nodes(render()).filter(n=>n.type==='Text').map(n=>n.children.filter(v=>typeof v==='string').join('')).join('|');
  async function settle(){for(let i=0;i<12;i++){render();await Promise.allSettled([...tasks]);await tick();}return render();}
  function click(label){const button=nodes(render()).find(n=>n.props.accessibilityLabel===label);assert.ok(button,'missing '+label);if(!button.props.disabled)button.props.onPress();return button;}
  const input=value=>{const n=nodes(render()).find(n=>n.props.accessibilityLabel==='정정할 기록 내용');assert.ok(n);n.props.onChangeText(value);};
  return {api,model,calls,render,settle,text,click,input,client:()=>api.createDailyRevisionClient(1,origin),setDate:value=>date=value,
    changeAccount:()=>{generation++;listeners.forEach(fn=>fn(null));},appState:value=>states.forEach(fn=>fn(value)),
    unmount:()=>{mounted=false;for(const value of slots.values())value?.cleanup?.();}};
}
const rows=[],observations={};let finished=false,currentCase=null;
const progress=value=>fs.appendFileSync(path.join(out,'progress.jsonl'),JSON.stringify(value)+'\n');
process.on('beforeExit',()=>{if(!finished){fs.writeFileSync(path.join(out,'results','incomplete.json'),JSON.stringify({status:'ERROR',currentCase,cases:rows}),{flag:'wx'});process.exitCode=1;}});
async function check(case_id,fn){currentCase=case_id;progress({case_id,phase:'BEGIN'});try{await fn();rows.push({case_id,status:'PASS'});}catch(error){rows.push({case_id,status:'FAIL',error:String(error.stack)});}progress(rows[rows.length-1]);}
async function selected(e){e.render();await e.settle();e.click('저장 기록 선택');await e.settle();}
async function correction(e){await selected(e);e.input('운동 30분');e.click('정정 내용 확인');await e.settle();}

async function bridge(){
  const python=process.env.NOIE_TEST_PYTHON;if(!python)throw Error('EXISTING_PYTHON_REQUIRED');
  const env=Object.fromEntries(['SYSTEMROOT','WINDIR','PATH','TEMP','TMP','COMSPEC','PATHEXT'].filter(k=>process.env[k]).map(k=>[k,process.env[k]]));
  Object.assign(env,{DATABASE_URL:'',OPENAI_API_KEY:'',PYTHON_DOTENV_DISABLED:'1',PYTHONDONTWRITEBYTECODE:'1',NOIE_C_TEST_OUTPUT:out});
  const child=spawn(python,['-I','-B',path.join(root,'../backend/evals/c_daily_life/revision_ui_bridge.py')],{env,stdio:['pipe','pipe','pipe']});
  const pending=new Map();let id=0,stderr='',exited=false,exitCode=null;child.stderr.on('data',d=>stderr+=d);readline.createInterface({input:child.stdout}).on('line',line=>{let v;try{v=JSON.parse(line);}catch{return;}const p=pending.get(v.id);if(p){pending.delete(v.id);clearTimeout(p.timer);v.error?p.reject(Error(v.trace||v.error)):p.resolve(v.value);}});
  child.on('exit',code=>{exited=true;exitCode=code;for(const p of pending.values()){clearTimeout(p.timer);p.reject(Error('BRIDGE_EXIT:'+code+':'+stderr.slice(-2000)));}pending.clear();});
  function call(command){if(exited)return Promise.reject(Error('BRIDGE_ALREADY_EXITED'));const n=++id;return new Promise((resolve,reject)=>{const timer=setTimeout(()=>{pending.delete(n);reject(Error('BRIDGE_TIMEOUT'));},15000);pending.set(n,{resolve,reject,timer});child.stdin.write(JSON.stringify({...command,id:n})+'\n');});}
  return {call,transport:async(url,o)=>{const v=await call({op:'request',path:new URL(url).pathname+new URL(url).search,method:o.method,...(o.body?{body:JSON.parse(o.body)}:{})});return response(v.body,v.status);},
    close:async()=>{let timeout=false;if(!exited){const ended=new Promise(resolve=>child.once('exit',resolve));const timer=setTimeout(()=>{timeout=true;child.kill();},10000);child.stdin.end(JSON.stringify({op:'close'})+'\n');await ended;clearTimeout(timer);}if(stderr)fs.writeFileSync(path.join(out,'bridge-stderr.txt'),stderr,{flag:'wx'});fs.writeFileSync(path.join(out,'bridge-process.json'),JSON.stringify({pid:child.pid,exit:exitCode,child_exited:exited,timeout,retries:0}),{flag:'wx'});assert.equal(exitCode,0);assert.equal(timeout,false);}};
}

(async()=>{
  await check('origin_missing_and_public_origin_blocked_before_auth',async()=>{for(const origin of ['', 'https://example.com']){const e=environment({origin});await assert.rejects(()=>e.client().list());assert.equal(e.calls.length,0);}});
  await check('render_read_only_bounded_dedup_no_persistent_cache',async()=>{const e=environment();e.render();await e.settle();for(let i=0;i<5;i++)e.render();assert.equal(e.calls.length,2);assert.ok(e.calls.every(c=>c.method==='GET'));assert.ok(e.calls[1].url.endsWith('?limit=30'));const c=e.client();await Promise.all([c.list(),c.list()]);assert.equal(e.calls.length,4);observations.initial_GETs=2;});
  await check('explicit_two_step_correction_refreshes_current_content',async()=>{const e=environment();await correction(e);assert.equal(e.model.rows[0].summary,'운동 2시간');assert.equal(e.calls.filter(c=>c.url.endsWith('/execute')).length,0);e.click('변경 승인');e.click('변경 승인');await e.settle();assert.equal(e.model.rows[0].summary,'운동 30분');assert.ok(e.text().includes('운동 30분'));assert.ok(!e.text().includes('운동 2시간'));assert.equal(e.calls.filter(c=>c.url.endsWith('/execute')).length,1);assert.equal(e.calls.length,9);observations.correction_total_requests=9;});
  await check('withdrawal_never_cancels_schedule_and_erases_old_display',async()=>{const e=environment();await selected(e);e.click('기록 철회 확인');await e.settle();e.click('변경 승인');await e.settle();assert.equal(e.model.rows.length,0);assert.ok(!e.text().includes('운동 2시간'));assert.ok(e.calls.filter(c=>c.body).every(c=>!JSON.stringify(c.body).includes('schedule')));});
  await check('decline_review_never_confirms_or_executes',async()=>{const e=environment();await correction(e);e.click('승인 안 함');await e.settle();assert.ok(!e.calls.some(c=>c.url.endsWith('/confirm')||c.url.endsWith('/execute')));assert.equal(e.calls.filter(c=>c.url.endsWith('/reject')).length,1);assert.equal(e.model.rows[0].summary,'운동 2시간');});
  await check('reentry_reads_new_state_not_previous_component_memory',async()=>{const e=environment();await correction(e);e.click('변경 승인');await e.settle();e.unmount();const next=environment();next.model.rows=e.model.rows;next.render();await next.settle();assert.ok(next.text().includes('운동 30분'));assert.ok(!next.text().includes('운동 2시간'));assert.ok(next.calls.every(c=>c.method==='GET'));});
  await check('account_switch_hides_records_review_and_inflight_response',async()=>{const gate=defer();const e=environment({transport:async()=>gate.promise});e.render();await tick();e.changeAccount();gate.resolve(response({user_id:uid}));await e.settle();assert.equal(e.text(),'');assert.equal(e.calls.length,1);const ready=environment();await correction(ready);ready.changeAccount();assert.equal(ready.text(),'');});
  await check('offline_refresh_erases_sensitive_old_display_without_success',async()=>{let fail=false;const e=environment({transport:async(url)=>{if(fail)throw Error('SENSITIVE_SERVER_ERROR');return response(url.endsWith('/account')?{user_id:uid}:[row()]);}});e.render();await e.settle();assert.ok(e.text().includes('운동 2시간'));fail=true;e.click('기록 다시 불러오기');await e.settle();assert.ok(!e.text().includes('운동 2시간'));assert.ok(!e.text().includes('SENSITIVE_SERVER_ERROR'));assert.ok(e.text().includes('불러오지 못'));});
  await check('background_clears_draft_and_foreground_reads_fresh',async()=>{const e=environment();await correction(e);e.appState('background');assert.ok(!e.text().includes('운동'));e.model.rows=[];e.appState('active');await e.settle();assert.ok(!e.text().includes('운동'));assert.ok(!e.calls.some(c=>c.url.endsWith('/execute')));});
  await check('date_change_invalidates_old_review_without_writing',async()=>{const e=environment();await correction(e);e.setDate('2026-11-20');await e.settle();assert.ok(!e.text().includes('운동'));assert.ok(!e.calls.some(c=>c.url.endsWith('/confirm')));});
  await check('legacy_server_source_and_sensitive_local_copies_not_fallback',async()=>{const e=environment();const items=[{id:'server',type:'record',sourceMessageId:did},{id:'sensitive',type:'record',memoryType:'sensitive_event'},{id:'local',type:'record'},{id:'plan',type:'schedule'}];assert.deepEqual(e.api.visibleLocalDailyTraces(items).map(x=>x.id),['local','plan']);});
  await check('foreign_malformed_and_withdrawn_rows_fail_closed',async()=>{for(const extra of [{user_id:did},{revision_state:'withdrawn'},{revision_digest:null},{revision_sequence:1}]){const e=environment();e.model.rows=[{...row(),...extra}];await assert.rejects(()=>e.client().list());}});
  await check('transport_write_unknown_not_success_and_no_replay',async()=>{const e=environment();const client=e.client(),a=await client.prepare(await client.get(did),'correct','운동 30분');e.model.actions.get(a.action_id).status='failed';assert.equal(await client.confirm(a),'UNKNOWN');assert.ok(!e.calls.some(c=>c.url.endsWith('/execute')));});
  await check('partial_domain_success_refreshes_but_never_claims_final_success',async()=>{const e=environment();e.model.finalizeFailure=true;await correction(e);e.click('변경 승인');await e.settle();assert.ok(e.text().includes('불확실'));assert.ok(e.text().includes('운동 30분'));assert.ok(!e.text().includes('처리했어요'));assert.equal(e.calls.filter(c=>c.url.endsWith('/execute')).length,1);});
  await check('old_receipt_reads_only_and_no_restore',async()=>{const e=environment(),client=e.client(),a=await client.prepare(await client.get(did),'withdraw','');assert.equal(await client.confirm(a),'COMPLETED');const before=e.calls.length;assert.equal(await client.confirm(a),'HISTORICAL');assert.equal(e.calls.length,before+1);assert.equal(e.model.rows.length,0);});
  await check('selected_target_changes_before_prepare_are_rejected',async()=>{const e=environment(),c=e.client(),r=await c.get(did);e.model.rows[0].revision_digest='b'.repeat(64);await assert.rejects(()=>c.prepare(r,'correct','운동 30분'));assert.ok(!e.calls.some(c=>c.url.endsWith('/plan')));});
  await check('existing_screen_mounts_records_under_account_key',async()=>{const source=fs.readFileSync(path.join(root,'src/features/traces/DailyTraceSection.tsx'),'utf8');assert.ok(source.includes('<DailyRevisionRecords key={accountNamespace} selectedDate={selectedTraceDate}'));assert.ok(source.includes('items={visibleLocalDailyTraces(dailyTraces)}'));assert.ok(fs.readFileSync(path.join(root,'App.tsx'),'utf8').includes('accountNamespace={accountNamespace}'));});

  let b;
  try{
    b=await bridge();
    await check('real_RAM_ASGI_component_correct_withdraw_reentry_readonly',async()=>{const info=await b.call({op:'setup'});const e=environment({owner:info.owner,transport:b.transport});e.render();await e.settle();assert.ok(e.text().includes('2시간'));await selected(e);e.input('오늘 운동 30분 했어.');e.click('정정 내용 확인');await e.settle();const before=await b.call({op:'audit'});assert.equal(before.revisions,0);e.click('변경 승인');await e.settle();assert.ok(e.text().includes('30분'),e.text());assert.ok(!e.text().includes('2시간'));await selected(e);e.click('기록 철회 확인');await e.settle();e.click('변경 승인');await e.settle();assert.ok(!e.text().includes('30분'));const audit=await b.call({op:'audit'});assert.equal(audit.revisions,2);assert.ok(audit.original_summaries.some(s=>s.includes('2시간')));e.unmount();const again=environment({owner:info.owner,transport:b.transport});again.render();await again.settle();assert.ok(!again.text().includes('2시간'));assert.ok(again.calls.every(c=>c.method==='GET'));observations.real_ASGI_revision_count=audit.revisions;});
    await check('real_RAM_ASGI_stale_confirmation_refused_no_extra_revision',async()=>{const info=await b.call({op:'setup'});const e=environment({owner:info.owner,transport:b.transport}),c=e.client();const r=(await c.list())[0],first=await c.prepare(r,'correct','오늘 운동 30분 했어.'),other=await c.prepare(r,'correct','오늘 운동 45분 했어.');assert.equal(await c.confirm(first),'COMPLETED');await assert.rejects(()=>c.confirm(other));assert.equal((await b.call({op:'audit'})).revisions,1);});
    await check('real_RAM_ASGI_duplicate_approval_receipt_does_not_duplicate',async()=>{const info=await b.call({op:'setup'});const e=environment({owner:info.owner,transport:b.transport}),c=e.client();const a=await c.prepare((await c.list())[0],'correct','오늘 운동 30분 했어.');assert.equal(await c.confirm(a),'COMPLETED');assert.equal(await c.confirm(a),'HISTORICAL');assert.equal((await b.call({op:'audit'})).revisions,1);});
    await check('real_RAM_ASGI_explicit_decline_prevents_old_approval_execution',async()=>{const info=await b.call({op:'setup'});const e=environment({owner:info.owner,transport:b.transport});e.render();await e.settle();await selected(e);e.input('오늘 운동 30분 했어.');e.click('정정 내용 확인');await e.settle();e.click('승인 안 함');await e.settle();assert.ok(e.text().includes('거절했어요'));assert.ok(e.text().includes('2시간'));assert.ok(!e.calls.some(c=>c.url.endsWith('/execute')));const audit=await b.call({op:'audit'});assert.equal(audit.revisions,0);});
    await check('real_RAM_ASGI_owner_and_restriction_remove_past_display',async()=>{const info=await b.call({op:'setup'});const e=environment({owner:info.owner,transport:b.transport});e.render();await e.settle();await b.call({op:'restrict'});e.click('기록 다시 불러오기');await e.settle();assert.ok(!e.text().includes('2시간'));await b.call({op:'principal',other:true});await assert.rejects(()=>e.client().get(info.daily));assert.equal((await b.call({op:'audit'})).revisions,0);});
  }finally{if(b)await b.close();}
  const result={scope:'REAL_COMPONENT_CALLBACK_CLIENT_AND_STDIO_RAM_ASGI_NOT_BROWSER_SERVER',cases:rows,counts:{PASS:rows.filter(r=>r.status==='PASS').length,FAIL:rows.filter(r=>r.status==='FAIL').length},observations,blocked_network_attempts:blocked,HTTP_servers:0,browser:'NOT_RUN',Native:'NOT_RUN',model_calls:0};
  fs.writeFileSync(path.join(out,'results','client.json'),JSON.stringify(result,null,2),{flag:'wx'});finished=true;console.log(JSON.stringify(result.counts));process.exitCode=result.counts.FAIL?1:0;
})().catch(error=>{console.error(error);process.exitCode=1;});
