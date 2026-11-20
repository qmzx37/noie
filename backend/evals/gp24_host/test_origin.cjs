const fs=require('fs'),path=require('path'),assert=require('assert/strict');
const {originCheck}=require('./origin_check.cjs');
const origin='http://127.0.0.1:19524',rows=[];
function source(babel=false){return `var __webpack_modules__=({
"./src/noie/goalProgressApi.ts"(a,b,c){function createProgressCardClient(generation${babel?'':',configuredOrigin="'+origin+'"'}){${babel?'var configuredOrigin=arguments.length>1&&arguments[1]!==undefined?arguments[1]:"'+origin+'";':''}}},
"./build/appConstants.ts"(a,b,c){const API_BASE_URL="${origin}";},
"./build/authConfig.ts"(a,b,c){const SUPABASE_URL="https://noie-b6-auth.invalid";const SUPABASE_PUBLISHABLE_KEY="sb_publishable_synthetic_b6";}});`;}
function check(name,fn){fn();rows.push({case_id:name,status:'PASS'});}
check('method_default_parameter',()=>assert.equal(originCheck(source(),origin).status,'PASS'));
check('observed_babel_default_parameter',()=>assert.equal(originCheck(source(true),origin).status,'PASS'));
check('property_function_supported',()=>assert.equal(originCheck(source().replaceAll('"(a,b,c){','":function(a,b,c){'),origin).status,'PASS'));
check('missing_module_rejected',()=>assert.throws(()=>originCheck(source().replace('goalProgressApi.ts','other.ts'),origin)));
check('duplicate_table_rejected',()=>assert.throws(()=>originCheck(source()+source(),origin)));
check('wrong_origin_rejected',()=>assert.throws(()=>originCheck(source(), 'http://127.0.0.1:19525')));
check('modified_babel_condition_rejected',()=>assert.throws(()=>originCheck(source(true).replace('length>1','length>2'),origin)));
check('dynamic_origin_rejected_without_eval',()=>assert.throws(()=>originCheck(source().replace('configuredOrigin="'+origin+'"','configuredOrigin=(()=>{throw Error("must not run")})()'),origin)));
check('operational_auth_rejected',()=>assert.throws(()=>originCheck(source().replace('noie-b6-auth.invalid','example.supabase.co'),origin)));
const actual=originCheck(fs.readFileSync(process.argv[2],'utf8'),origin);
const out={cases:rows,counts:{PASS:rows.length,FAIL:0},actual_bundle:actual,actual_browsers:0,actual_HTTP_servers:0};
fs.writeFileSync(path.join(process.argv[3],'results','origin-static.json'),JSON.stringify(out,null,2),{flag:'wx'});
console.log(JSON.stringify({counts:out.counts,actual_bundle:actual.status}));
