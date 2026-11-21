// Fixed-clock product helpers, App restore closure and real component callbacks.
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),assert=require('node:assert/strict');
const ts=require('typescript'),{performance}=require('node:perf_hooks');
const {environment,bridge,row,response,defer,tick,setScenario}=require('./dailyRevision.test.cjs');
const out=path.resolve(process.env.NOIE_C_TEST_OUTPUT),root=path.resolve(__dirname,'..');
const originalTZ=process.env.TZ;process.env.TZ='Asia/Seoul';
let now='2026-11-21T14:59:30.000Z';
class FixedDate extends Date {constructor(...args){super(...(args.length?args:[now]));}static now(){return Date.parse(now);}}
const disk=new Map(),writes=[];
const port={loadStringValue:async k=>disk.get(k)??null,loadJsonValue:async(k,f)=>disk.has(k)?JSON.parse(disk.get(k)):f,
  saveStringValue:async(k,v)=>{writes.push(k);disk.set(k,v);},saveJsonValue:async(k,v)=>{writes.push(k);disk.set(k,JSON.stringify(v));},removeStorageValue:async k=>{writes.push(k);disk.delete(k);}};
const e0=environment({DateClass:FixedDate,storagePort:port});
const maintenance=e0.load('src/noie/dataMaintenanceLogic.ts'),actions=e0.load('src/features/traces/dailyTraceActions.ts');
const dates=e0.load('src/noie/dateUtils.ts'),account=e0.load('src/noie/accountStorage.ts');
const {STORAGE_KEYS}=e0.load('src/constants/storageKeys.ts');
const {normalizeDailyTraces}=e0.load('src/noie/normalize.ts');
const makeLong=(body,updatedAt,extra={})=>({id:'long-1',dateKey:'2026-11-19',body,createdAt:'2026-11-19T01:00:00Z',updatedAt,...extra});
const flatten=n=>!n||typeof n!=='object'?[]:[n,...n.children.flatMap(flatten)];
const snapshot=n=>JSON.stringify(n);
const cases=[],observations={};let finished=false;
process.on('beforeExit',()=>{if(!finished){fs.writeFileSync(path.join(out,'results','incomplete-date.json'),JSON.stringify({cases,status:'ERROR'}),{flag:'wx'});process.exitCode=1;}});
async function check(case_id,fn){setScenario(case_id);const start=performance.now();try{await fn();cases.push({case_id,status:'PASS',ms:performance.now()-start});}catch(error){cases.push({case_id,status:'FAIL',error:String(error.stack)});}fs.appendFileSync(path.join(out,'date-progress.jsonl'),JSON.stringify(cases.at(-1))+'\n');}
async function select(e){e.render();await e.settle();e.click('저장 기록 선택');await e.settle();}
async function review(e){await select(e);e.input('오늘 운동 30분 했어.');e.click('정정 내용 확인');await e.settle();}
const appSource=fs.readFileSync(path.join(root,'App.tsx'),'utf8');
const ast=ts.createSourceFile('App.tsx',appSource,ts.ScriptTarget.Latest,true,ts.ScriptKind.TSX);let restoreSource;
(function visit(n){if(ts.isVariableDeclaration(n)&&n.name.getText(ast)==='loadSavedData')restoreSource=n.initializer.getText(ast);ts.forEachChild(n,visit);})(ast);
assert.ok(restoreSource,'REAL_APP_RESTORE_REQUIRED');
const restoreJS=ts.transpileModule('const restore='+restoreSource+';', {compilerOptions:{target:ts.ScriptTarget.ES2020,module:ts.ModuleKind.CommonJS}}).outputText;
async function restore(storage){const state={};const sandbox={Date:FixedDate,console:{log:()=>{}},...maintenance,STORAGE_KEYS,
  normalizeDailyTraces,createEmptySession:()=>({id:'synthetic-session'}),createId:()=> 'synthetic-id',
  loadStringValue:storage.loadStringValue,saveJsonValue:storage.saveJsonValue};
  for(const name of ['Sessions','ActiveSessionId','DailyTraces','DailyLongRecords','DreamTorchId','Projects','ProjectMessages','IsHydrated'])sandbox['set'+name]=v=>{state[name]=v;};
  vm.runInNewContext(restoreJS+'\nthis.invoke=restore;',sandbox);await sandbox.invoke();return state;}
const storage=char=>account.createAccountStorage('noie_u_'+char.repeat(64));
(async()=>{try{
  await check('KST_midnight_and_UTC_control_use_device_calendar',async()=>{
    for(const [zone,a,b] of [['Asia/Seoul','2026-11-21','2026-11-22'],['UTC','2026-11-21','2026-11-21']]){
      process.env.TZ=zone;now='2026-11-21T14:59:59.999Z';assert.equal(dates.getLocalDateString(new FixedDate()),a);
      now='2026-11-21T15:00:00.000Z';assert.equal(dates.getLocalDateString(new FixedDate()),b);
    }process.env.TZ='Asia/Seoul';now='2026-11-21T14:59:30.000Z';
  });
  await check('server_rows_are_grouped_by_local_creation_instant_not_today',async()=>{
    for(const [zone,day,other] of [['Asia/Seoul','2026-11-22','2026-11-21'],['UTC','2026-11-21','2026-11-22']]){
      process.env.TZ=zone;const e=environment({DateClass:FixedDate,initialDate:day});e.model.rows=[{...row(),created_at:'2026-11-21T15:00:00Z'}];e.render();await e.settle();assert.ok(e.text().includes('2시간'));
      e.setDate(other);await e.settle();assert.ok(!e.text().includes('2시간'));assert.ok(e.calls.every(q=>q.method==='GET'));e.unmount();
    }process.env.TZ='Asia/Seoul';
  });
  await check('restore_chooses_latest_instant_across_ISO_offsets',async()=>{
    disk.clear();writes.length=0;const s=storage('a');await s.saveJsonValue(STORAGE_KEYS.dailyLongRecords,[makeLong('old','2026-11-21T00:30:00+09:00'),makeLong('corrected','2026-11-20T16:00:00Z')]);writes.length=0;
    const state=await restore(s);assert.equal(state.DailyLongRecords.length,1);assert.equal(state.DailyLongRecords[0].body,'corrected');assert.equal(state.DailyLongRecords[0].dateKey,'2026-11-19');assert.equal(writes.length,0);
  });
  await check('restore_equivalent_instants_keep_first_record',async()=>{const result=maintenance.normalizeDailyLongRecords([makeLong('first','2026-11-21T01:00:00+09:00'),makeLong('second','2026-11-20T16:00:00Z')],()=> 'unused');assert.equal(result.length,1);assert.equal(result[0].body,'first');});
  await check('restore_invalid_timestamp_cannot_displace_known_later_edit',async()=>{for(const records of [[makeLong('valid',now),makeLong('invalid','unknown')],[makeLong('invalid','unknown'),makeLong('valid',now)]]){assert.equal(maintenance.normalizeDailyLongRecords(records,()=> 'unused')[0].body,'valid');}});
  await check('past_local_edit_replay_preserves_date_id_creation_without_duplicate',async()=>{const prior=[makeLong('old','2026-11-20T00:00:00Z')];const once=actions.saveDailyLongRecordInList(prior,'2026-11-19','title','corrected','not-used',now);const replay=actions.saveDailyLongRecordInList(once,'2026-11-19','title','corrected','not-used',now);assert.equal(replay.length,1);assert.equal(replay[0].id,prior[0].id);assert.equal(replay[0].dateKey,prior[0].dateKey);assert.equal(replay[0].createdAt,prior[0].createdAt);assert.equal(replay[0].updatedAt,now);});
  await check('cancel_plan_preserves_reported_fact_on_another_day',async()=>{const record={id:'fact',type:'record',title:'Reported exercise',date:'2026-11-19'},plan={id:'plan',type:'schedule',date:'2026-11-22'};const rows=[plan,record],next=actions.cancelDailyTraceSchedule(rows,'plan',now);assert.equal(next[1],record);assert.equal(snapshot(next[1]),snapshot(record));assert.equal(next[0].status,'cancelled');assert.equal(actions.cancelDailyTraceSchedule(next,'plan',now),next);});
  await check('account_storage_restore_does_not_mix_namespaces',async()=>{disk.clear();const a=storage('a'),b=storage('b');await a.saveJsonValue(STORAGE_KEYS.dailyLongRecords,[makeLong('A',now)]);await b.saveJsonValue(STORAGE_KEYS.dailyLongRecords,[makeLong('B',now)]);assert.equal((await restore(a)).DailyLongRecords[0].body,'A');assert.equal((await restore(b)).DailyLongRecords[0].body,'B');});
  await check('date_change_first_render_hides_previous_editor_and_approval',async()=>{const e=environment({DateClass:FixedDate});await review(e);assert.ok(e.text().includes('30분'));e.setDate('2026-11-20');const tree=e.render({flush:false});assert.ok(!snapshot(tree).includes('30분'));assert.ok(!flatten(tree).some(n=>n.props.accessibilityLabel==='변경 승인'));e.flushEffects();await e.settle();assert.ok(e.calls.every(q=>!q.url.endsWith('/confirm')));e.unmount();});
  await check('background_mount_does_not_request_or_show_sensitive_rows',async()=>{const e=environment({DateClass:FixedDate,initialAppState:'background'});e.render();await e.settle();assert.equal(e.calls.length,0);assert.equal(e.text(),'');e.appState('active');await e.settle();assert.equal(e.calls.length,2);assert.ok(e.text().includes('2시간'));e.unmount();});
  await check('duplicate_active_events_do_not_refetch_or_discard_editor',async()=>{const e=environment({DateClass:FixedDate});await select(e);e.input('unsaved explicit draft');const before=e.calls.length;e.appState('active');e.appState('active');await e.settle();assert.equal(e.calls.length,before);assert.ok(snapshot(e.render()).includes('unsaved explicit draft'));e.unmount();});
  await check('date_change_in_background_waits_for_one_active_refresh',async()=>{const e=environment({DateClass:FixedDate});e.render();await e.settle();e.appState('background');const before=e.calls.length;e.setDate('2026-11-20');e.render();await e.settle();assert.equal(e.calls.length,before);assert.equal(e.text(),'');e.appState('active');await e.settle();assert.equal(e.calls.length,before+2);assert.ok(!e.text().includes('2시간'));assert.ok(e.calls.every(q=>q.method==='GET'));e.unmount();});
  await check('late_response_after_background_and_account_switch_is_discarded',async()=>{const gate=defer();const e=environment({DateClass:FixedDate,transport:async()=>gate.promise});e.render();await tick();e.appState('background');e.changeAccount();gate.resolve(response({user_id:row().user_id}));await e.settle();assert.equal(e.text(),'');assert.equal(e.calls.length,1);e.unmount();});
  await check('offline_reentry_and_legacy_cache_fail_closed_without_write',async()=>{const e=environment({DateClass:FixedDate,transport:async()=>{throw Error('SYNTHETIC_PRIVATE_TRANSPORT');}});e.render();await e.settle();assert.ok(!e.text().includes('2시간'));assert.ok(!e.text().includes('SYNTHETIC_PRIVATE_TRANSPORT'));assert.ok(e.calls.every(q=>q.method==='GET'));const filtered=e.api.visibleLocalDailyTraces([{id:'old',type:'record',sourceMessageId:row().id},{id:'sensitive',type:'record',memoryType:'sensitive_event'},{id:'local',type:'record'}]);assert.deepEqual(filtered.map(x=>x.id),['local']);e.unmount();});
  if(!process.argv.includes('--local-only')){
    const b=await bridge();try{
      await check('RAM_ASGI_past_creation_day_survives_correction_across_midnight',async()=>{
        now='2026-11-21T14:59:30.000Z';const info=await b.call({op:'setup',clock_now:now,record_created_at:'2026-11-19T14:30:00Z'});
        const e=environment({DateClass:FixedDate,initialDate:'2026-11-19',owner:info.owner,transport:b.transport});e.render();await e.settle();assert.ok(e.text().includes('2시간'));const before=await b.call({op:'audit'});
        await review(e);const prepared=await b.call({op:'audit'});assert.equal(prepared.revisions,0);
        now='2026-11-21T15:00:30.000Z';await b.call({op:'set_clock',clock_now:now});e.click('변경 승인');await e.settle();assert.ok(e.text().includes('30분'),e.text());assert.ok(!e.text().includes('2시간'));
        const after=await b.call({op:'audit'});assert.equal(after.original_created_at,before.original_created_at);assert.equal(after.original_updated_at,before.original_updated_at);assert.equal(after.revisions,1);assert.equal(after.revision_times[0],now.replace('.000Z','+00:00'));assert.equal(snapshot(after.domain),snapshot(before.domain));
        e.unmount();const again=environment({DateClass:FixedDate,initialDate:'2026-11-19',owner:info.owner,transport:b.transport});again.render();await again.settle();assert.ok(again.text().includes('30분'));assert.ok(again.calls.every(q=>q.method==='GET'));again.setDate('2026-11-22');await again.settle();assert.ok(!again.text().includes('30분'));again.unmount();observations.past_correction={before,after};
      });
      await check('RAM_ASGI_duplicate_then_withdraw_old_receipt_and_reentry_no_restore',async()=>{const info=await b.call({op:'setup',clock_now:now}),e=environment({DateClass:FixedDate,owner:info.owner,transport:b.transport}),c=e.client();const target=(await c.list())[0],plan=await c.prepare(target,'correct','오늘 운동 30분 했어.');assert.equal(await c.confirm(plan),'COMPLETED');assert.equal(await c.confirm(plan),'HISTORICAL');const fresh=(await c.list())[0],withdraw=await c.prepare(fresh,'withdraw','');assert.equal(await c.confirm(withdraw),'COMPLETED');assert.equal(await c.confirm(plan),'HISTORICAL');assert.equal((await b.call({op:'audit'})).revisions,2);const again=environment({DateClass:FixedDate,initialDate:'2026-11-22',owner:info.owner,transport:b.transport});again.render();await again.settle();assert.ok(!again.text().includes('30분'));assert.ok(!again.text().includes('2시간'));assert.ok(again.calls.every(q=>q.method==='GET'));again.unmount();});
      await check('RAM_ASGI_read_reentry_is_DML_zero_and_restriction_removes_old_content',async()=>{const info=await b.call({op:'setup',clock_now:now}),e=environment({DateClass:FixedDate,initialDate:'2026-11-22',owner:info.owner,transport:b.transport});e.render();await e.settle();assert.ok(e.text().includes('2시간'));await b.call({op:'restrict'});e.appState('background');e.appState('active');await e.settle();assert.ok(!e.text().includes('2시간'));assert.ok(e.calls.every(q=>q.method==='GET'));e.unmount();});
    }finally{await b.close();}
    await check('RAM_ASGI_GET_read_and_reentry_observations_have_DML_zero',async()=>{const result=JSON.parse(fs.readFileSync(path.join(out,'results','asgi-bridge.json'),'utf8'));const reads=result.requests.filter(r=>r.method==='GET');assert.ok(reads.length>10);assert.ok(reads.every(r=>r.DML===0));assert.ok(result.requests.every(r=>r.scenario));assert.equal(result.safety.network_attempts,0);assert.equal(result.safety.non_ram_database_attempts,0);observations.read_only={requests:reads.length,DML:0,safety:result.safety};});
  }
  const samples=[];const records=Array.from({length:30},(_,i)=>makeLong('synthetic',now,{id:String(i),dateKey:'2026-11-'+String(i%10+1).padStart(2,'0')}));
  for(let j=0;j<5;j++){const start=performance.now();for(let i=0;i<1000;i++)maintenance.normalizeDailyLongRecords(records,()=> 'unused');samples.push(performance.now()-start);}
  observations.restore_benchmark={records:30,iterations:1000,samples_ms:samples};
  const result={scope:'FIXED_CLOCK_HELPERS_APP_RESTORE_COMPONENT_CALLBACKS_AND_RAM_ASGI_NOT_BROWSER',cases,observations,counts:{PASS:cases.filter(x=>x.status==='PASS').length,FAIL:cases.filter(x=>x.status==='FAIL').length},real_servers:0,browser:'NOT_RUN',Native:'NOT_RUN',model_calls:0};
  fs.writeFileSync(path.join(out,'results','date-restore.json'),JSON.stringify(result,null,2),{flag:'wx'});console.log(JSON.stringify(result.counts));finished=true;process.exitCode=result.counts.FAIL?1:0;
}finally{if(originalTZ===undefined)delete process.env.TZ;else process.env.TZ=originalTZ;}})().catch(error=>{console.error(error);process.exitCode=1;});
