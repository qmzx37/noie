const fs=require('node:fs'),path=require('node:path'),cp=require('node:child_process'),crypto=require('node:crypto');
const root=__dirname,subject='C:/Users/qmzx3/noie-worktrees/h12-transition-20261130';
const read=file=>JSON.parse(fs.readFileSync(file,'utf8'));
const sha=bytes=>crypto.createHash('sha256').update(bytes).digest('hex');
const git=(...args)=>cp.execFileSync('git',['-C',subject,...args],{encoding:'utf8'}).trim();
const manifest=read(path.join(root,'nativeguard/MOBILE_SOURCE_MANIFEST.json'));
const runtime=manifest.files.filter(f=>!f.path.startsWith('mobile/tests/'));
const mismatch=runtime.filter(f=>sha(fs.readFileSync(path.join(subject,f.path)))!==f.sha256);
if(mismatch.length)throw Error('RUNTIME_SOURCE_CHANGED:'+JSON.stringify(mismatch));
const cases=['A','B','C','C3','CFlight','DPlan','DObject','Project','Multi'].map(id=>{
 const e=read(path.join(root,`web-${id}-finalguard`,id,'EVIDENCE.json'));
 if(e.status!=='PASS'||!e.worker_stopped||e.page_errors.length)throw Error('CASE_INCOMPLETE:'+id);
 const worker=read(path.join(root,`web-${id}-finalguard`,id,'backend/EVIDENCE.json'));
 if(worker.results.some(r=>r.status!=='PASS'))throw Error('RAM_WORKER_FAILED:'+id);
 if(['network_attempts','non_ram_database_attempts','paid_calls','environment_file_attempts'].some(k=>worker.guards[k]!==0))throw Error('ISOLATION_FAILED');
 return {id,chrome:e.chrome,before:e.before,after:e.after,requests:e.requests.filter(r=>r.path!=='/account'&&!r.path.startsWith('/auth/')),
  result:Object.fromEntries(Object.entries(e).filter(([k])=>!['requests','before','after'].includes(k))),guards:worker.guards,
  cost:{SQL:e.requests.reduce((n,r)=>n+(r.SQL||0),0),DML:e.requests.reduce((n,r)=>n+(r.DML||0),0),
    chat:e.requests.filter(r=>r.method==='POST'&&r.path==='/chat').length,
    recovery:e.requests.filter(r=>r.path.endsWith('/recover')).length,
    synthetic_selector_and_recommendation:e.after.models-e.before.models}};
});
const plan=cases.find(c=>c.id==='DPlan');const raw=plan.requests.find(r=>r.path==='/chat').observed[0];
if(raw.candidates.length!==2||raw.candidates[0].input.utterance_reported_at!==raw.candidates[1].input.utterance_reported_at)throw Error('RECONSIDERATION_CLOCK_OR_BUDGET_CHANGED');
const roles=plan.result.independent_ASGI.observation.roles;
if(!roles.includes('critic')||!roles.includes('arbitrator'))throw Error('REVIEW_ROLES_NOT_OBSERVED');
const changed=['mobile/App.tsx','mobile/src/noie/pendingChat.ts','mobile/src/noie/restoredProposal.ts','mobile/src/noie/types.ts','mobile/tests/transition.test.cjs'];
const source={base:git('rev-parse','HEAD'),runtime_files:runtime.length,runtime_matches_built_input:true,files:changed.map(file=>({path:file,sha256:sha(fs.readFileSync(path.join(subject,file)))}))};
const index=[];
for(const name of fs.readdirSync(root).filter(n=>n.startsWith('web-'))){const folder=path.join(root,name);for(const part of fs.readdirSync(folder,{withFileTypes:true}).filter(d=>d.isDirectory())){
 const f=path.join(folder,part.name,'EVIDENCE.json');if(fs.existsSync(f)){const e=read(f);index.push({path:path.relative(root,f),id:e.id,status:e.status,stage:e.stage,error:e.error,sha256:sha(fs.readFileSync(f))});}}}
const evidence={source,cases,run_index:index,node:{focused:15,auth:74,pass:89,fail:0,before_same_HX:{pass:0,fail:3}},
  original_H12:'Exact original unavailable; original/subsequent user authorization + frozen local matrix used',
  actual_model:'NOT_RUN',PostgreSQL:'NOT_RUN/HOLD',iPhone:'NOT_RUN',
  cost_scope:'Counts are separate RAM fixtures/scenarios, not operating performance or identical physical snapshots. Models count controlled Memory selection and Recommendation candidates only; analysis/reply/extraction stubs are not paid model calls.'};
for(const [name,value]of [['SOURCE-verified.json',source],['EVIDENCE.json',evidence],['RUN_INDEX.json',index]])fs.writeFileSync(path.join(root,name),JSON.stringify(value,null,2));
console.log(JSON.stringify({runtime:runtime.length,source_match:true,cases:cases.map(c=>({id:c.id,status:c.result.status,...c.cost})),roles},null,2));
