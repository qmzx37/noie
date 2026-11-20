// Read known Webpack AST only; never eval or execute the bundle.
const fs=require('fs'),ts=require('C:/noie/mobile/node_modules/typescript');
function originCheck(source,expected) {
  const url=new URL(expected);if(url.protocol!=='http:'||url.hostname!=='127.0.0.1'||!url.port||url.origin!==expected)throw Error('NONCANONICAL_ORIGIN');
  const ast=ts.createSourceFile('bundle.js',source,ts.ScriptTarget.Latest,true,ts.ScriptKind.JS);
  if(ast.parseDiagnostics.length)throw Error('BUNDLE_PARSE');
  const unwrap=n=>{while(n&&ts.isParenthesizedExpression(n))n=n.expression;return n;};
  const tables=[];function visit(n){if(ts.isVariableDeclaration(n)&&ts.isIdentifier(n.name)&&n.name.text==='__webpack_modules__')tables.push(unwrap(n.initializer));ts.forEachChild(n,visit);}visit(ast);
  if(tables.length!==1||!tables[0]||!ts.isObjectLiteralExpression(tables[0]))throw Error('WEBPACK_TABLE_NOT_UNIQUE');
  function body(suffix) {
    const members=tables[0].properties.filter(m=>m.name&&ts.isStringLiteral(m.name)&&m.name.text.replaceAll('\\','/').endsWith(suffix));
    if(members.length!==1)throw Error('MODULE_NOT_UNIQUE');const m=members[0];
    const fn=ts.isMethodDeclaration(m)?m:ts.isPropertyAssignment(m)?m.initializer:null;
    if(!fn||!fn.body||(!ts.isMethodDeclaration(fn)&&!ts.isArrowFunction(fn)&&!ts.isFunctionExpression(fn)))throw Error('MODULE_SHAPE');
    return fn.body;
  }
  function literal(module,symbol,parameter=false) {
    const shape=n=>{n=unwrap(n);const kids=[];ts.forEachChild(n,c=>{kids.push(shape(c));});return [n.kind,ts.isIdentifier(n)||ts.isLiteralExpression(n)?n.text:null,kids];};
    const expression=text=>ts.createSourceFile('known.js',text,ts.ScriptTarget.Latest,true,ts.ScriptKind.JS).statements[0].expression;
    const same=(a,b)=>JSON.stringify(shape(a))===JSON.stringify(shape(b));
    const found=[];function walk(n){
      if(!parameter&&ts.isVariableDeclaration(n)&&ts.isIdentifier(n.name)&&n.name.text===symbol&&n.initializer&&ts.isStringLiteral(n.initializer))found.push(n.initializer.text);
      if(parameter&&ts.isFunctionDeclaration(n)&&n.name?.text===symbol){
        const p=n.parameters[1];
        if(n.parameters.length===2&&p?.initializer&&ts.isStringLiteral(p.initializer))found.push(p.initializer.text);
        else if(n.parameters.length===1&&n.body){
          const first=n.body.statements[0];const declarations=first&&ts.isVariableStatement(first)?first.declarationList.declarations:[];
          const d=declarations.length===1?declarations[0]:null,init=d?.initializer;
          if(d&&ts.isIdentifier(d.name)&&d.name.text==='configuredOrigin'&&init&&ts.isConditionalExpression(init)&&
              same(init.condition,expression('arguments.length > 1 && arguments[1] !== undefined'))&&same(init.whenTrue,expression('arguments[1]'))&&ts.isStringLiteral(init.whenFalse))found.push(init.whenFalse.text);
        }
      }
      ts.forEachChild(n,walk);
    }walk(body(module));if(found.length!==1)throw Error('LITERAL_BINDING_NOT_UNIQUE');return found[0];
  }
  const api=literal('/src/noie/goalProgressApi.ts','createProgressCardClient',true);
  const base=literal('/appConstants.ts','API_BASE_URL');
  const auth=literal('/authConfig.ts','SUPABASE_URL');
  const key=literal('/authConfig.ts','SUPABASE_PUBLISHABLE_KEY');
  if(api!==expected||base!==expected||auth!=='https://noie-b6-auth.invalid'||key!=='sb_publishable_synthetic_b6')throw Error('ORIGIN_OR_AUTH_MISMATCH');
  if(source.includes('noie-backend.onrender.com')||source.includes('mbfkdxwqvzmptdchcnxe.supabase.co'))throw Error('OPERATIONAL_FALLBACK');
  return {status:'PASS',API_origin:api,page_origin:expected,auth_mode:'B6_RESERVED_PROXY_TO_SAME_LOOPBACK_ONLY',analysis:'AST_NO_EXECUTION',browser_starts:0};
}
module.exports={originCheck};
if(require.main===module){try{console.log(JSON.stringify(originCheck(fs.readFileSync(process.argv[2],'utf8'),process.argv[3])));}catch(error){console.log(JSON.stringify({status:'FAIL',error:error.message}));process.exitCode=1;}}
