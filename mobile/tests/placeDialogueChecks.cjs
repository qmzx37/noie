const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),assert=require('node:assert/strict');
const ts=require(process.argv[2]),out=path.resolve(process.argv[3]);fs.mkdirSync(out,{recursive:false});
let calls=[],status=200,loss=false;
const mod={exports:{}};
const source=fs.readFileSync(path.join(__dirname,'../src/noie/noieApi.ts'),'utf8');
vm.runInNewContext(ts.transpileModule(source,{compilerOptions:{module:ts.ModuleKind.CommonJS}}).outputText,{
  module:mod,exports:mod.exports,require:id=>{
    if(id.includes('appConstants'))return {API_BASE_URL:'http://127.0.0.1:54321'};
    if(id==='expo-crypto')return {randomUUID:()=> 'synthetic-request-id'};
    if(id.includes('scheduleCompletionError'))return {scheduleCompletionError:()=>null};
    if(id.includes('chatAuthFetch'))return {fetchChatWithAuth:async(url,raw)=>{
      calls.push({url,body:JSON.parse(raw)});if(loss)throw Error('response lost');
      return {ok:status===200,status,json:async()=>({reply:'서버 확인 안내',place_dialogue:true,request_id:'server-ref'})};}};
    throw Error('UNEXPECTED_IMPORT '+id);
  }});
const run=opts=>mod.exports.requestChatReply('이 장소 변경을 승인할게.',[],opts);
const checks={
  ordinary_has_no_place_authority:async()=>{await run({conversationId:'c'});assert.equal(calls[0].body.place_dialogue_ref,undefined);assert.equal(calls[0].body.place_review,undefined);},
  only_server_reference_roundtripped:async()=>{await run({conversationId:'c',placeDialogueRef:'server-ref'});assert.equal(calls[0].body.place_dialogue_ref,'server-ref');assert.equal(calls[0].body.preview_digest,undefined);assert.equal(calls[0].body.identity_id,undefined);},
  no_direct_approval_endpoint:async()=>{await run({placeDialogueRef:'server-ref'});assert.equal(calls.length,1);assert.ok(calls[0].url.endsWith('/chat'));},
  loss_never_auto_retries:async()=>{loss=true;await assert.rejects(()=>run({placeDialogueRef:'server-ref'}));assert.equal(calls.length,1);},
  forbidden_response_is_not_success:async()=>{status=403;await assert.rejects(()=>run({placeDialogueRef:'server-ref'}));assert.equal(calls.length,1);},
  no_place_card_rendering:async()=>{const chat=fs.readFileSync(path.join(__dirname,'../src/features/chat/ChatFeature.tsx'),'utf8');assert.ok(!chat.includes('PlaceMemoryCard'));assert.ok(chat.includes('ScheduleDetails'));assert.ok(chat.includes('DailyTraceCandidateCard'));},
};
(async()=>{const results=[];for(const[id,test]of Object.entries(checks)){calls=[];status=200;loss=false;try{await test();results.push({id,status:'PASS',calls});}catch(e){results.push({id,status:'FAIL',error:String(e),calls});}}
fs.writeFileSync(path.join(out,'EVIDENCE.json'),JSON.stringify({scope:'CLIENT_MOCK',results},null,2));console.log(JSON.stringify(results.map(({id,status})=>({id,status}))));process.exitCode=results.some(x=>x.status!=='PASS')?1:0;})();
