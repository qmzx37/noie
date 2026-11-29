// Execute the actual App non-analysis message projection, not a copied handler.
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),assert=require('node:assert/strict');
const ts=require(process.argv[2]),out=path.resolve(process.argv[3]);fs.mkdirSync(out);
const filename=path.join(__dirname,'../App.tsx'),text=fs.readFileSync(filename,'utf8');
const source=ts.createSourceFile(filename,text,ts.ScriptTarget.Latest,true,ts.ScriptKind.TSX);
let branch,projection;
function find(node){
 if(ts.isIfStatement(node)&&node.expression.getText(source)==='chatData.schedule || !chatData.analysis')branch=node;
 ts.forEachChild(node,find);
}find(source);assert.ok(branch);
function callback(node){
 if(ts.isCallExpression(node)&&node.expression.getText(source)==='updateSession')projection=node.arguments[1];
 ts.forEachChild(node,callback);
}callback(branch.thenStatement);assert.ok(projection);
const sandbox={module:{exports:{}},assistantMessageId:'assistant',shouldGenerateTitle:false,trimmedText:'query',
 proposalViewForReply:(_reply,data)=>data.proposal_view,Date};
vm.createContext(sandbox);
vm.runInContext(ts.transpileModule('module.exports='+projection.getText(source),{compilerOptions:{module:ts.ModuleKind.CommonJS}}).outputText,sandbox);
const original={id:'s',title:'saved',messages:[{id:'user',role:'user',text:'question',createdAt:'original-user-time'},
 {id:'assistant',role:'assistant',isLoading:true,createdAt:'original-assistant-time'}]};
const rows=[];
for(const [id,flags,expected] of [
 ['task_read',{task_response:'task-response-v1'},true],
 ['task_judgment',{task_response:'task-response-v1',proposal_view:{version:'proposal-view-v1'}},true],
 ['legacy_place',{place_dialogue:true},true],['legacy_object',{object_dialogue:true},true],
 ['legacy_review',{place_review:{}},true],['unknown_marker',{task_response:'other'},false],
 ['ordinary_unmarked',{},false],['missing_id',{task_response:'task-response-v1',user_message_id:null},false]]){
 sandbox.chatData={reply:'source-bound answer',analysis:null,analysis_status:'NOT_RUN',state_summary:'task results',
 conversation_id:'server-conversation',user_message_id:'server-message',request_id:'server-request',...flags};
 const before=JSON.stringify(original),result=sandbox.module.exports(original),message=result.messages[1];
 assert.equal(JSON.stringify(original),before);assert.equal(message.text,sandbox.chatData.reply);
 assert.equal(message.createdAt,'original-assistant-time');assert.equal(result.messages[0].text,'question');
 assert.equal(!!message.dailyBackendSource,expected);
 if(expected){assert.equal(message.dailyBackendSource.messageId,'server-message');assert.equal(message.dailyBackendSource.conversationId,'server-conversation');}
 for(const key of ['dailyTraceCandidate','dailyTraceStatus','memoryPolicy','saveDecision'])assert.equal(message[key],undefined);
 rows.push({id,status:'PASS',source_bound:expected,no_record_card:true,source_preserved:true});
}
assert.ok(!text.includes('TaskApprovalCard'));
fs.writeFileSync(path.join(out,'EVIDENCE.json'),JSON.stringify({scope:'Actual App AST projection; not browser/native',results:rows},null,2));
console.log(JSON.stringify(rows));
