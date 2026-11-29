const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),assert=require('node:assert/strict');
const ts=require(process.argv[2]),out=path.resolve(process.argv[3]);fs.mkdirSync(out,{recursive:false});
let calls=[],status=200,loss=false;
const mod={exports:{}};
vm.runInNewContext(ts.transpileModule(fs.readFileSync(path.join(__dirname,'../src/noie/noieApi.ts'),'utf8'),{
  compilerOptions:{module:ts.ModuleKind.CommonJS}}).outputText,{
  module:mod,exports:mod.exports,require:id=>{
    if(id.includes('appConstants'))return {API_BASE_URL:'http://synthetic.invalid'};
    if(id==='expo-crypto')return {randomUUID:()=> 'synthetic-request-id'};
    if(id.includes('scheduleCompletionError'))return {scheduleCompletionError:()=>null};
    if(id.includes('chatAuthFetch'))return {fetchChatWithAuth:async(url,raw)=>{
      calls.push({url,body:JSON.parse(raw)});if(loss)throw Error('synthetic lost response');
      return {ok:status===200,status,json:async()=>({reply:'사물 변경 확인',analysis:null,analysis_status:'NOT_RUN',object_dialogue:true,
        request_id:'server-request',user_message_id:'server-source',conversation_id:'server-conversation'})};}};
    throw Error('UNEXPECTED_IMPORT '+id);
  }});
const run=opts=>mod.exports.requestChatReply('이 사물 변경을 승인할게',[],opts);
const checks={
  ordinary_no_object_reference:async()=>{await run({conversationId:'c'});assert.equal(calls[0].body.object_dialogue_ref,undefined);},
  exact_server_reference_only:async()=>{await run({conversationId:'c',objectDialogueRef:'server-ref'});assert.equal(calls[0].body.object_dialogue_ref,'server-ref');
    for(const field of ['preview_digest','identity_id','confirmed','revision'])assert.equal(calls[0].body[field],undefined);},
  only_one_chat_no_direct_execute:async()=>{await run({objectDialogueRef:'server-ref'});assert.equal(calls.length,1);assert.ok(calls[0].url.endsWith('/chat'));},
  response_preserves_source_fields:async()=>{const data=await run({objectDialogueRef:'server-ref'});assert.equal(data.object_dialogue,true);assert.equal(data.user_message_id,'server-source');},
  loss_no_automatic_retry:async()=>{loss=true;await assert.rejects(()=>run({objectDialogueRef:'ref'}));assert.equal(calls.length,1);},
  conflict_not_success:async()=>{status=409;await assert.rejects(()=>run({objectDialogueRef:'ref'}));assert.equal(calls.length,1);},
  app_binding_static_check:async()=>{const app=fs.readFileSync(path.join(__dirname,'../App.tsx'),'utf8');
    assert.ok(app.includes('objectDialogueRequestId: chatData.object_dialogue ? chatData.request_id'));
    assert.ok(app.includes('chatData.place_dialogue || chatData.object_dialogue || chatData.task_response === "task-response-v1") && chatData.conversation_id && chatData.user_message_id'));
    assert.ok(app.includes('objectTurn ? undefined : scheduleOverride'));},
  no_new_object_ui_static_check:async()=>{const chat=fs.readFileSync(path.join(__dirname,'../src/features/chat/ChatFeature.tsx'),'utf8');
    assert.ok(!chat.includes('ObjectApprovalCard'));assert.ok(chat.includes('ScheduleDetails'));assert.ok(chat.includes('DailyTraceCandidateCard'));},
};
(async()=>{const results=[];for(const[id,test]of Object.entries(checks)){calls=[];status=200;loss=false;try{await test();results.push({id,status:'PASS',calls});}
catch(error){results.push({id,status:'FAIL',error:String(error),calls});}}
fs.writeFileSync(path.join(out,'EVIDENCE.json'),JSON.stringify({scope:'CLIENT_MOCK plus explicitly named static App checks; not browser or native',results},null,2));
console.log(JSON.stringify(results.map(({id,status})=>({id,status}))));process.exitCode=results.some(x=>x.status!=='PASS')?1:0;})();
