// Real Daily helpers/callback and account-storage wrapper; memory storage port only.
const fs=require('fs'),path=require('path'),vm=require('vm'),assert=require('assert/strict');
const {performance}=require('perf_hooks');const crypto=require('crypto');
const ts=require(process.argv[2]),out=path.resolve(process.argv[3]),root=path.resolve(process.argv[4]||path.join(__dirname,'..'));
fs.mkdirSync(out,{recursive:false});
const disk=new Map(),writes=[],observations={};const port={
  loadStringValue:async k=>disk.get(k)??null,
  loadJsonValue:async(k,fallback)=>disk.has(k)?JSON.parse(disk.get(k)):fallback,
  saveStringValue:async(k,v)=>{writes.push(k);disk.set(k,v);},
  saveJsonValue:async(k,v)=>{writes.push(k);disk.set(k,JSON.stringify(v));},
  removeStorageValue:async k=>{writes.push(k);disk.delete(k);},
};
const cache=new Map();
function load(file){
  file=path.resolve(file);if(cache.has(file))return cache.get(file).exports;
  if(!file.startsWith(root+path.sep))throw Error('OUTSIDE_MOBILE_TREE');
  if(file===path.join(root,'src/noie/storage.ts'))return port;
  const module={exports:{}};cache.set(file,module);
  const js=ts.transpileModule(fs.readFileSync(file,'utf8'),{compilerOptions:{target:ts.ScriptTarget.ES2020,module:ts.ModuleKind.CommonJS}}).outputText;
  vm.runInNewContext(js,{exports:module.exports,module,Date,console:{log:()=>{}},process:{env:{}},
    require:id=>{if(!id.startsWith('.'))throw Error('UNEXPECTED_MODULE:'+id);return load(path.resolve(path.dirname(file),id+'.ts'));}}, {filename:file});
  return module.exports;
}
const actions=load(path.join(root,'src/features/traces/dailyTraceActions.ts'));
const feature=load(path.join(root,'src/features/traces/traceFeature.ts'));
const account=load(path.join(root,'src/noie/accountStorage.ts'));
const {STORAGE_KEYS}=load(path.join(root,'src/constants/storageKeys.ts'));
const first='2026-11-21T01:00:00.000Z',second='2026-11-21T02:00:00.000Z';
const make=(type='schedule',more={})=>({id:'target',type,title:'Synthetic plan',date:'2026-11-22',createdAt:'2026-11-20T01:00:00Z',updatedAt:'2026-11-20T01:00:00Z',...more});
const copy=x=>JSON.parse(JSON.stringify(x));
const app=fs.readFileSync(path.join(root,'App.tsx'),'utf8');
const tree=ts.createSourceFile('App.tsx',app,ts.ScriptTarget.Latest,true,ts.ScriptKind.TSX);let callbackSource;
function visit(node){if(ts.isVariableDeclaration(node)&&node.name.getText(tree)==='deleteScheduleById')callbackSource=node.initializer.getText(tree);ts.forEachChild(node,visit);}visit(tree);
assert.ok(callbackSource,'REAL_APP_CALLBACK_REQUIRED');
const callbackJS=ts.transpileModule('const callback = '+callbackSource+';',{compilerOptions:{target:ts.ScriptTarget.ES2020,module:ts.ModuleKind.CommonJS}}).outputText;
function caller(items,storage){
  const state={items,notices:[]};const sandbox={dailyTraces:items,cancelDailyTraceSchedule:actions.cancelDailyTraceSchedule,
    setDailyTraces:value=>{state.items=value;},saveJsonValue:storage.saveJsonValue,STORAGE_KEYS,
    setDailyTraceCleanupMessage:text=>state.notices.push(text),Date:class extends Date{constructor(...args){super(args.length?args[0]:first);}}};
  vm.runInNewContext(callbackJS+'\nthis.invoke=callback;',sandbox);return {state,invoke:sandbox.invoke};
}
const storage=()=>account.createAccountStorage('noie_u_'+'a'.repeat(64));
const checks={
  performed_record_is_not_a_plan:async()=>{const items=[make('record',{title:'Sensitive reported event',memoryType:'sensitive_event'})];const next=actions.cancelDailyTraceSchedule(items,'target',first);assert.equal(next,items);},
  ambiguous_ids_do_not_cancel_another_record:async()=>{const items=[make('schedule'),make('record',{title:'Sensitive reported event'})];assert.equal(actions.cancelDailyTraceSchedule(items,'target',first),items);const c=caller(items,storage());assert.equal((await c.invoke('target')).didDelete,false);assert.equal(writes.length,0);assert.equal(c.state.notices.length,0);},
  completed_plan_cannot_be_cancelled_as_unperformed:async()=>{for(const fields of [{isDone:true},{completed:true},{completedAt:first},{status:'completed'},{status:'done'}]){const items=[make('schedule',fields)];assert.equal(actions.cancelDailyTraceSchedule(items,'target',second),items);}},
  replay_preserves_first_cancellation:async()=>{const items=[make()];const once=actions.cancelDailyTraceSchedule(items,'target',first);const again=actions.cancelDailyTraceSchedule(once,'target',second);assert.equal(again,once);assert.equal(again[0].cancelledAt,first);assert.equal(again[0].updatedAt,first);},
  deleted_item_never_reclassified_or_exposed:async()=>{for(const fields of [{status:'deleted'},{deletedAt:first},{isDeleted:true},{isCancelled:true},{cancelledAt:first}]){const items=[make('schedule',fields)];assert.equal(actions.cancelDailyTraceSchedule(items,'target',second),items);}},
  non_plan_types_unchanged:async()=>{for(const type of ['record','quote','goal']){const items=[make(type)];assert.equal(actions.cancelDailyTraceSchedule(items,'target',first),items);}},
  pending_plan_is_cancelled_without_changing_content:async()=>{for(const type of ['schedule','todo']){const before=make(type,{sourceText:'Synthetic user plan',sourceMessageId:'source',progressPercent:15});const result=actions.cancelDailyTraceSchedule([before],'target',first)[0];assert.equal(result.status,'cancelled');assert.equal(result.cancelledAt,first);for(const key of Object.keys(before).filter(k=>k!=='updatedAt'))assert.deepEqual(result[key],before[key]);assert.equal(before.cancelledAt,undefined);}},
  unknown_target_and_untouched_rows_keep_identity:async()=>{const items=[make(),make('record',{id:'other'})];assert.equal(actions.cancelDailyTraceSchedule(items,'missing',first),items);const next=actions.cancelDailyTraceSchedule(items,'target',first);assert.equal(next[1],items[1]);},
  app_rejects_wrong_target_without_storage_or_sensitive_notice:async()=>{const c=caller([make('record',{title:'Synthetic sensitive event'})],storage());const r=await c.invoke('target');observations.invalid_target={writes:writes.length,notices:c.state.notices.length,returned_title:r.title};assert.equal(r.didDelete,false);assert.equal(r.title,'');assert.equal(writes.length,0);assert.equal(c.state.notices.length,0);},
  app_persists_cancellation_and_replay_has_no_write:async()=>{const s=storage();const c=caller([make()],s);const r=await c.invoke('target');observations.first_cancel_writes=writes.length;assert.equal(r.didDelete,true);assert.equal(writes.length,1);const loaded=await s.loadJsonValue(STORAGE_KEYS.dailyTraces,[]);assert.equal(loaded[0].cancelledAt,first);assert.equal(feature.isCancelledTraceItem(loaded[0]),true);writes.length=0;const retry=caller(loaded,s);const again=await retry.invoke('target');observations.replay_cancel_writes=writes.length;assert.equal(again.didDelete,false);assert.equal(writes.length,0);assert.equal(retry.state.notices.length,0);},
  namespaces_stay_separate_after_persisted_cancel:async()=>{const a=storage(),b=account.createAccountStorage('noie_u_'+'b'.repeat(64));await b.saveJsonValue(STORAGE_KEYS.dailyTraces,[make('record',{title:'Other account report'})]);writes.length=0;await caller([make()],a).invoke('target');assert.equal(writes.length,1);assert.ok(writes[0].startsWith('noie_u_'+'a'.repeat(64)));assert.equal((await b.loadJsonValue(STORAGE_KEYS.dailyTraces,[]))[0].title,'Other account report');},
};
(async()=>{const rows=[];for(const [case_id,test]of Object.entries(checks)){disk.clear();writes.length=0;try{await test();rows.push({case_id,status:'PASS'});}catch(e){rows.push({case_id,status:'FAIL',error:String(e)});}}
const fixture=Array.from({length:32},(_,i)=>make(i%2?'record':'schedule',{id:String(i)}));
const timings={};for(const target of ['0','missing']){const samples=[];for(let pass=0;pass<5;pass++){const start=performance.now();for(let i=0;i<10000;i++)actions.cancelDailyTraceSchedule(fixture,target,first);samples.push(performance.now()-start);}timings[target]=samples;}
const source_hashes={};for(const file of ['App.tsx','src/features/traces/dailyTraceActions.ts','src/noie/accountStorage.ts'])source_hashes[file]=crypto.createHash('sha256').update(fs.readFileSync(path.join(root,file))).digest('hex');
const result={scope:'REAL_DAILY_HELPER_CALLBACK_ACCOUNT_STORAGE_WITH_MEMORY_PORT_NOT_UI',subject_root:root,source_hashes,cases:rows,observations,counts:{PASS:rows.filter(r=>r.status==='PASS').length,FAIL:rows.filter(r=>r.status==='FAIL').length},sql_calls:0,network_calls:0,model_calls:0,benchmark:{fixture_items:32,iterations:10000,samples_ms:timings}};
fs.writeFileSync(path.join(out,'result.json'),JSON.stringify(result,null,2),{flag:'wx'});console.log(JSON.stringify(result.counts));process.exitCode=result.counts.FAIL?1:0;})();
