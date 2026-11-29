// Actual App routing initializers with isolated transport responses; no network.
const fs=require('fs'),path=require('path'),vm=require('vm'),assert=require('assert/strict');
const ts=require(process.argv[2]),out=path.resolve(process.argv[3]);
fs.mkdirSync(out,{recursive:false});
const root=path.resolve(__dirname,'..'),cache=new Map();
function load(file){
  file=path.resolve(root,file);if(!path.extname(file))file+='.ts';
  if(cache.has(file))return cache.get(file).exports;
  const module={exports:{}};cache.set(file,module);
  const text=fs.readFileSync(file,'utf8');
  const js=ts.transpileModule(text,{compilerOptions:{target:ts.ScriptTarget.ES2020,module:ts.ModuleKind.CommonJS}}).outputText;
  vm.runInNewContext(js,{module,exports:module.exports,console,Date,Map,Set,__DEV__:false,
    require:id=>{assert.ok(id.startsWith('.'),'Unexpected external module '+id);return load(path.resolve(path.dirname(file),id));}});
  return module.exports;
}
const memory=load('src/noie/memoryLogic.ts'),routing=load('src/noie/saveRoutingLogic.ts');
const dreams=load('src/features/dreams/dreamRoutingLogic.ts');
const admissionFile=path.join(root,'src/noie/achievementAdmission.ts');
const admission=fs.existsSync(admissionFile)?load(admissionFile):{restrictAchievementRoute:r=>r,canOfferAchievement:()=>true};
const app=fs.readFileSync(path.join(root,'App.tsx'),'utf8');
const ast=ts.createSourceFile('App.tsx',app,ts.ScriptTarget.Latest,true,ts.ScriptKind.TSX);
const names=['analysis','saveDecision','localMemoryPolicy','decisionMemoryPolicy','baseMemoryPolicy','memoryPolicy','routingResult','routedMemoryPolicy'];
const snippets=[];
function visit(node){
  if(ts.isVariableDeclaration(node)&&names.includes(node.name.getText(ast))&&node.initializer){
    const name=node.name.getText(ast),expr=node.initializer.getText(ast);
    if(name==='analysis'&&!expr.includes('chatData.analysis'))return;
    if(name==='routingResult'&&!expr.includes('resolvePrimarySaveRoute'))return;
    if(!snippets.some(x=>x.name===name))snippets.push({name,expr});
  }
  ts.forEachChild(node,visit);
}
visit(ast);assert.equal(snippets.length,names.length,'APP_ROUTING_BOUNDARY_CHANGED');
function run(text,decision,extra={}){
  const box={...memory,...routing,...dreams,...admission,trimmedText:text,
    traceCandidate:null,earlyScheduleRoute:null,dailyTraces:[],dailyLongRecords:[],projects:[],pendingRoutineAdjustment:null,
    recentDreamReference:null,dreamTorchId:null,chatData:{reply:'시간이 된다면 다음 행동을 검토해 보세요.',
      conversation_id:'owned-conversation',user_message_id:'owned-source',
      analysis:{input:text,user_view:{emotion_axis:{}},save_decision:decision},...extra}};
  const js=ts.transpileModule(`(()=>{${snippets.map(s=>`const ${s.name}=${s.expr};`).join('\n')}
    return {routingResult,routedMemoryPolicy,analysis};})()`,{compilerOptions:{target:ts.ScriptTarget.ES2020}}).outputText;
  return vm.runInNewContext(js,box);
}
const completed={memoryType:'achievement',savePolicy:'ask',saveTargets:['daily_piece','daily_trace'],importance:90,
  displayCategory:'성과',reason:'사용자 수행 보고',intentCategory:'completed_achievement',eventTense:'past',
  userActionRequired:true,uiType:'trace_confirm',subjectScope:'self',selfRelevance:'direct',shouldStore:true};
const original='저장한 공부 목표와 현재 상태, 다가오는 일정을 고려해 공부를 시작할지 미룰지 추천해줘.';
const oldCard={id:'bad',role:'assistant',dailyMemoryPolicy:{type:'achievement'},dailyTraceCandidate:{type:'record',title:original},
  analysis:{input:original,save_decision:null},dailyBackendSource:{conversationId:'owned-conversation',messageId:'owned-source'},
  saveRoutingResult:{route:'achievement',originalText:original}};
function evaluateFunction(text,box){return vm.runInNewContext(ts.transpileModule(`(${text})`,{
  compilerOptions:{target:ts.ScriptTarget.ES2020,jsx:ts.JsxEmit.React}}).outputText,box);}
const checks={
  AC01:()=>{const r=run(original,null);assert.notEqual(r.routedMemoryPolicy.type,'achievement');},
  AC02:()=>{const r=run('내일 코드 구현을 시작할 계획이야.',null);assert.notEqual(r.routedMemoryPolicy.type,'achievement');},
  AC03:()=>{const r=run('시간이 되면 코드 구현을 시작해 볼까?',null);assert.notEqual(r.routedMemoryPolicy.type,'achievement');},
  AC04:()=>{const r=run('코드 구현을 시작하고 싶어.',null);assert.notEqual(r.routedMemoryPolicy.type,'achievement');},
  AC05:()=>{const r=run('오늘 코드 구현을 완료했어.',completed);assert.equal(r.routedMemoryPolicy.type,'achievement');assert.equal(r.routedMemoryPolicy.requiresConfirmation,true);},
  AC06:()=>{const r=run('오늘 코드 구현을 완료했어. 다음에는 무엇을 할까?',completed,
    {proposal_view:{content_role:'proposal',activity_evidence:'not_established_by_this_proposal',execution_authority:'none'}});
    assert.equal(r.routedMemoryPolicy.type,'achievement');},
  AC07:()=>{const r=run('오늘 코드 구현을 완료했어.',completed,{analysis:{input:'다른 원문',user_view:{emotion_axis:{}},save_decision:completed}});
    assert.notEqual(r.routedMemoryPolicy.type,'achievement');},
  AC08:()=>{const r=run('코드 구현을 시작할 계획이야.',{...completed,eventTense:'future'});assert.notEqual(r.routedMemoryPolicy.type,'achievement');},
  AC09:()=>{const r=run('오늘 코드 구현을 완료했어.',completed,{user_message_id:null});assert.notEqual(r.routedMemoryPolicy.type,'achievement');},
  AC10:()=>{for(const type of ['sensitive_event','schedule','dream'])assert.equal(admission.canOfferAchievement({dailyMemoryPolicy:{type}}),true);},
  AC11:()=>{const r=run(original,null);const m={role:'assistant',analysis:r.analysis,dailyMemoryPolicy:{type:'achievement'},
    dailyBackendSource:{conversationId:'owned-conversation',messageId:'owned-source'},saveRoutingResult:{route:'achievement',originalText:original}};
    assert.equal(admission.canOfferAchievement(m),false);},
  AC12:()=>{const text='오늘 코드 구현을 완료했어.';assert.equal(admission.canOfferAchievement({
    dailyMemoryPolicy:{type:'achievement'},dailyBackendSource:{conversationId:'owned-conversation',messageId:'owned-source'},
    analysis:{input:text,save_decision:{...completed,saveTargets:null}},saveRoutingResult:{route:'completed_action',originalText:text}}),false);},
  AC13:()=>{assert.equal(admission.canOfferAchievement({dailyMemoryPolicy:{type:'achievement'},saveRoutingResult:{route:'routine_record'}}),true);},
  AC14:()=>{const r=run('오늘 코드 구현을 완료했어.',{...completed,subjectScope:'other_person'});assert.notEqual(r.routedMemoryPolicy.type,'achievement');},
  AC15:()=>{const file=path.join(root,'src/features/chat/ChatFeature.tsx');
    const tree=ts.createSourceFile(file,fs.readFileSync(file,'utf8'),ts.ScriptTarget.Latest,true,ts.ScriptKind.TSX);
    const node=tree.statements.find(n=>ts.isFunctionDeclaration(n)&&n.name.text==='DailyTraceCandidateCard');
    assert.equal(evaluateFunction(node.getText(tree),admission)({message:oldCard,displayHelpers:{}}),null);},
  AC16:async()=>{let code;function find(n){if(ts.isVariableDeclaration(n)&&n.name.getText(ast)==='confirmDailyTrace')code=n.initializer.getText(ast);ts.forEachChild(n,find);}find(ast);
    let writes=0;const handle=evaluateFunction(code,{...admission,activeSession:{messages:[oldCard]},savingDailyTraceMessageIds:[],
      dailyConsentInFlight:{current:new Set()},setSavingDailyTraceMessageIds:()=>{writes++;}});
    await handle('bad');assert.equal(writes,0);},
};
(async()=>{const rows=[];for(const[id,test]of Object.entries(checks)){try{await test();rows.push({id,status:'PASS'});}catch(e){rows.push({id,status:'FAIL',error:String(e)});}}
const result={scope:'Actual App routing initializers / synthetic transport metadata, not real model',original_input:original,
  results:rows,files:[...cache.keys()].map(p=>path.relative(root,p)),network_calls:0};
fs.writeFileSync(path.join(out,'EVIDENCE.json'),JSON.stringify(result,null,2));
console.log(JSON.stringify(rows));process.exitCode=rows.some(r=>r.status==='FAIL')?1:0;})().catch(e=>{console.error(e);process.exitCode=1;});
