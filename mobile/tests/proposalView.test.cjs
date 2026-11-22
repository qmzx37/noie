// Actual TypeScript API/helper/components, synthetic transport to guarded RAM ASGI.
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),assert=require('node:assert/strict');
const {spawn}=require('node:child_process'),readline=require('node:readline'),ts=require('typescript');
const root=path.resolve(__dirname,'..'),out=path.resolve(process.env.NOIE_C_TEST_OUTPUT||'');
if(!process.env.NOIE_C_TEST_OUTPUT||!fs.statSync(path.join(out,'results')).isDirectory())throw Error('OUTPUT_REQUIRED');
let blocked=0;
const deny=()=>{blocked++;throw Error('REAL_NETWORK_FORBIDDEN');};
require('node:net').Socket.prototype.connect=deny;require('node:tls').connect=deny;global.fetch=deny;
const clone=x=>JSON.parse(JSON.stringify(x));
const VIEW={content_role:'proposal',activity_evidence:'not_established_by_this_proposal',execution_authority:'none'};
function environment(transport=async()=>{throw Error('TRANSPORT_NOT_CONFIGURED');}){
  const modules=new Map(),calls=[],events=[];
  const react={createElement:(type,props,...children)=>({type,props:props||{},children:children.flat(Infinity)}),Fragment:'Fragment'};
  function load(relative){
    let file=path.resolve(root,relative);
    if(!path.extname(file))file=['.ts','.tsx'].map(ext=>file+ext).find(f=>fs.existsSync(f));
    if(!file||!file.startsWith(root+path.sep))throw Error('SOURCE_BOUNDARY');
    if(modules.has(file))return modules.get(file).exports;
    const module={exports:{}};modules.set(file,module);
    const source=ts.transpileModule(fs.readFileSync(file,'utf8'),{fileName:file,reportDiagnostics:true,
      compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2020,jsx:ts.JsxEmit.React,esModuleInterop:true}});
    assert.equal(source.diagnostics.length,0);
    function req(id){
      if(id==='react')return react;
      if(id==='react-native')return {ActivityIndicator:'ActivityIndicator',ScrollView:'ScrollView',View:'View',Text:'Text',
        TextInput:'TextInput',TouchableOpacity:'TouchableOpacity',StyleSheet:{create:x=>x},Platform:{OS:'web'}};
      if(id==='expo-crypto')return {randomUUID:require('node:crypto').randomUUID};
      if(id.endsWith('ProjectFeature'))return {ProjectSidebarList:()=>null};
      if(id.endsWith('chatAuthFetch'))return {fetchChatWithAuth:async(url,body)=>{calls.push({url,body:JSON.parse(body)});return transport(url,JSON.parse(body));}};
      if(!id.startsWith('.'))throw Error('UNEXPECTED_MODULE:'+id);
      return load(path.relative(root,path.resolve(path.dirname(file),id)));
    }
    vm.runInNewContext(source.outputText,{module,exports:module.exports,require:req,console,Date,URL,process:{env:{}}},{filename:file});
    return module.exports;
  }
  const helper=load('src/noie/proposalView.ts'),component=load('src/features/chat/ChatFeature.tsx');
  function expand(node){
    if(!node||typeof node!=='object')return node;
    if(typeof node.type==='function')return expand(node.type({...node.props,children:node.children}));
    return {...node,children:node.children.map(expand)};
  }
  const nodes=n=>!n||typeof n!=='object'?[]:[n,...n.children.flatMap(nodes)];
  function render(messages){
    const event=name=>()=>events.push(name);
    const element=react.createElement(component.ChatScreen,{activeSession:{id:'session',messages},inputText:'',
      isHydrated:true,isSending:false,scrollViewRef:{current:null},savingDailyTraceMessageIds:[],displayHelpers:{},
      onChangeInputText:event('input'),onSendMessage:event('send'),onScheduleAction:event('schedule'),
      onToggleAdminView:event('admin'),onToggleSaveDecisionView:event('debug'),onConfirmDailyTrace:event('daily'),
      onDismissDailyTrace:event('dismiss'),onContentSizeChange:event('layout')});
    return expand(element);
  }
  function notices(tree){return nodes(tree).filter(n=>n.props.testID==='proposal-authority');}
  function text(tree){return nodes(tree).filter(n=>n.type==='Text').map(n=>n.children.filter(x=>typeof x==='string').join('')).join('|');}
  return {helper,render,notices,text,calls,events,api:()=>load('src/noie/noieApi.ts')};
}
const message=(response,extra={})=>({id:'assistant',role:'assistant',text:response.reply,reply:response.reply,
  analysis:response.analysis||undefined,createdAt:'2026-11-22T00:00:00Z',...extra});
async function bridge(){
  const python=process.env.NOIE_TEST_PYTHON;if(!python)throw Error('EXISTING_PYTHON_REQUIRED');
  const env=Object.fromEntries(['SYSTEMROOT','WINDIR','PATH','TEMP','TMP','COMSPEC','PATHEXT'].filter(k=>process.env[k]).map(k=>[k,process.env[k]]));
  Object.assign(env,{DATABASE_URL:'',OPENAI_API_KEY:'',PYTHON_DOTENV_DISABLED:'1',PYTHONDONTWRITEBYTECODE:'1',NOIE_C_TEST_OUTPUT:out});
  const child=spawn(python,['-I','-B',path.join(root,'../backend/evals/proposal_view_tests.py'),'--bridge',out,path.resolve(root,'..')],{env});
  let id=0,stderr='';const waiting=new Map();
  child.stderr.on('data',b=>stderr+=b);
  const lines=readline.createInterface({input:child.stdout});
  lines.on('line',line=>{if(!line.startsWith('{'))return;const value=JSON.parse(line),item=waiting.get(value.id);if(!item)return;waiting.delete(value.id);clearTimeout(item.timer);value.error?item.reject(Error(value.error)):item.resolve(value.result);});
  child.on('exit',code=>{for(const item of waiting.values()){clearTimeout(item.timer);item.reject(Error('BRIDGE_EXIT:'+code+stderr));}waiting.clear();});
  const call=body=>new Promise((resolve,reject)=>{const key=++id,timer=setTimeout(()=>{waiting.delete(key);reject(Error('BRIDGE_TIMEOUT'));child.kill();},30000);waiting.set(key,{resolve,reject,timer});child.stdin.write(JSON.stringify({id:key,...body})+'\n');});
  return {call,async close(){child.stdin.end();await new Promise((resolve,reject)=>{const timer=setTimeout(()=>{child.kill();reject(Error('BRIDGE_CLOSE_TIMEOUT'));},10000);child.on('exit',code=>{clearTimeout(timer);fs.writeFileSync(path.join(out,'bridge-process.json'),JSON.stringify({exit:code,stderr}),{flag:'wx'});code===0?resolve():reject(Error(stderr));});});}};
}
const rows=[],observations={};
async function check(id,fn){try{await fn();rows.push({id,status:'PASS'});}catch(error){rows.push({id,status:'FAIL',error:String(error.stack)});}}
(async()=>{
 let b;
 try{
  await check('CV01_projection_is_exact_public_shape',async()=>{const e=environment();assert.deepEqual(clone(e.helper.readProposalView(VIEW)),VIEW);
    assert.notEqual(e.helper.readProposalView(VIEW),VIEW);
    for(const value of [null,undefined,[],true,'completed',{...VIEW,execution_authority:'execute'},{...VIEW,activity_evidence:'verified'},{...VIEW,token:'private'}])assert.equal(e.helper.readProposalView(value),undefined);});
  await check('CV02_actual_chat_screen_readonly_notice_no_execution',async()=>{const e=environment();const tree=e.render([message({reply:'의존성 그래프를 시각화해 보세요.'},{proposalView:VIEW})]);
    assert.equal(e.notices(tree).length,1);assert.ok(e.text(tree).includes('의존성 그래프'));assert.equal(e.notices(tree)[0].props.onPress,undefined);
    assert.equal(e.calls.length,0);assert.equal(e.events.length,0);});
  await check('CV03_analysis_branch_notice_once',async()=>{const e=environment();const axes=Object.fromEntries('FADJCGTR'.split('').map(k=>[k,'Low']));
    const analysis={input:'합성 원문',user_view:{state_summary:'합성 상태',primary_axis:{like:'Mid',dislike:'Low'},emotion_axis:axes},admin_view:{},source:'rule_based'};
    assert.equal(e.notices(e.render([message({reply:'검토해 보세요.',analysis},{proposalView:VIEW})])).length,1);});
  await check('CV04_user_report_and_legacy_not_inferred_completed',async()=>{const e=environment();
    assert.equal(e.notices(e.render([message({reply:'오늘 운동했어.'},{role:'user',proposalView:VIEW})])).length,0);
    assert.equal(e.notices(e.render([message({reply:'기존 메시지'})])).length,0);
    assert.equal(e.helper.proposalViewForReply('다른 로컬 응답',{reply:'서버 제안',proposal_view:VIEW}),undefined);});
  await check('CV05_actual_result_and_schedule_not_downgraded',async()=>{const e=environment();const tree=e.render([message({reply:'일정 1건을 저장했어요.'},
      {schedule:{status:'COMPLETED',questions:[]}})]);assert.equal(e.notices(tree).length,0);assert.ok(e.text(tree).includes('일정 1건'));assert.equal(e.events.length,0);});
  await check('CV06_loading_error_and_malformed_view_not_promoted',async()=>{const e=environment();for(const extra of [{isLoading:true},{error:'실패'},{proposalView:{...VIEW,execution_authority:'execute'}}]){
    const tree=e.render([message({reply:'제안'},{proposalView:VIEW,...extra})]);assert.equal(e.notices(tree).length,0);}});
  b=await bridge();
  await check('CV07_real_API_RAM_ASGI_to_actual_screen',async()=>{await b.call({op:'setup'});
    const e=environment(async(url,body)=>{const r=await b.call({op:'chat',body});return {ok:r.status===200,status:r.status,json:async()=>r.body};});
    const response=await e.api().requestChatReply('작업 순서를 추천해줘.',[]);
    assert.deepEqual(response.proposal_view,VIEW);
    const m=message(response,{proposalView:e.helper.proposalViewForReply(response.reply,response)});
    assert.equal(e.notices(e.render([m])).length,1);assert.ok(e.text(e.render([m])).includes('의존성 그래프'));
    const audit=await b.call({op:'audit'});assert.equal(audit.recommendations,1);assert.equal(audit.daily,0);assert.equal(audit.progress,0);
    observations.actual_response=response;observations.actual_audit=audit;});
  await check('CV08_transport_replay_preserves_bound_view_without_model',async()=>{await b.call({op:'setup'});
    const e=environment(async(url,body)=>{const first=await b.call({op:'chat',body}),second=await b.call({op:'chat',body});assert.deepEqual(first,second);
      return {ok:second.status===200,status:second.status,json:async()=>second.body};});
    const response=await e.api().requestChatReply('작업 순서를 추천해줘.',[]);assert.deepEqual(response.proposal_view,VIEW);
    const audit=await b.call({op:'audit'});assert.equal(audit.model_calls,1);assert.equal(audit.recommendations,1);});
  await check('CV09_readonly_reentry_cannot_write',async()=>{await b.call({op:'setup'});
    const e=environment(async(url,body)=>{const r=await b.call({op:'chat',body});return {ok:r.status===200,status:r.status,json:async()=>r.body};});
    const response=await e.api().requestChatReply('작업 순서를 추천해줘.',[]);
    const restored=clone(message(response,{proposalView:e.helper.proposalViewForReply(response.reply,response)}));
    const before=await b.call({op:'audit'});for(let i=0;i<10;i++)assert.equal(e.notices(e.render([restored])).length,1);
    assert.equal(e.notices(e.render([restored]))[0].props.onPress,undefined);
    assert.deepEqual(await b.call({op:'audit'}),before);assert.equal(e.events.length,0);assert.equal(e.calls.length,1);});
  await check('CV10_real_user_report_has_no_proposal_view',async()=>{await b.call({op:'setup'});
    const e=environment(async(url,body)=>{const r=await b.call({op:'chat',body});return {ok:r.status===200,status:r.status,json:async()=>r.body};});
    const response=await e.api().requestChatReply('오늘 운동했어.',[]);assert.equal(response.proposal_view,undefined);
    assert.equal(e.notices(e.render([message(response)])).length,0);assert.equal((await b.call({op:'audit'})).recommendations,0);});
 }finally{if(b)await b.close();}
 const result={scope:'REAL_COMPONENT_API_HELPER_WITH_STDIO_RAM_ASGI_NOT_BROWSER',cases:rows,observations,
   counts:{PASS:rows.filter(r=>r.status==='PASS').length,FAIL:rows.filter(r=>r.status==='FAIL').length},
   blocked_network_attempts:blocked,real_servers:0,browser:'NOT_RUN',iPhone:'NOT_RUN'};
 fs.writeFileSync(path.join(out,'results','client.json'),JSON.stringify(result,null,2),{flag:'wx'});
 console.log(JSON.stringify(result.counts));process.exitCode=result.counts.FAIL?1:0;
})().catch(error=>{fs.writeFileSync(path.join(out,'fatal.json'),JSON.stringify({error:String(error.stack)}),{flag:'wx'});console.error(error);process.exitCode=1;});
