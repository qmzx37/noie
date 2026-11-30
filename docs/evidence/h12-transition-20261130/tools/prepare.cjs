const fs=require('node:fs'),path=require('node:path'),cp=require('node:child_process'),crypto=require('node:crypto');
const root=path.join(__dirname,process.argv[2]||'.'),subject='C:/Users/qmzx3/noie-worktrees/h12-transition-20261130';
fs.mkdirSync(root,{recursive:true});
const git=(...a)=>cp.execFileSync('git',['-C',subject,...a],{encoding:'utf8'}).trim();
const files=[...new Set([...git('ls-files','mobile').split(/\r?\n/),...git('ls-files','--others','--exclude-standard','mobile').split(/\r?\n/)].filter(Boolean))];
const manifest=[];
for(const file of files){const from=path.join(subject,file),to=path.join(root,'product',file);if(!fs.existsSync(from))continue;fs.mkdirSync(path.dirname(to),{recursive:true});fs.copyFileSync(from,to);manifest.push({path:file,sha256:crypto.createHash('sha256').update(fs.readFileSync(from)).digest('hex')});}
const modules=path.join(root,'product/mobile/node_modules');if(!fs.existsSync(modules))fs.symlinkSync('C:/noie/mobile/node_modules',modules,'junction');
const prior='C:/Users/qmzx3/AppData/Local/Temp/noie-d1-place-efficiency-web-20261127-1';
fs.mkdirSync(path.join(root,'config'),{recursive:true});
for(const file of ['build_web.cjs','config/entry.tsx','config/backendConfig.ts','config/authConfig.ts'])fs.copyFileSync(path.join(prior,file),path.join(root,file));
const daily='http://noie-restore-api.invalid';
fs.writeFileSync(path.join(root,'MOBILE_SOURCE_MANIFEST.json'),JSON.stringify({subject,head:git('rev-parse','HEAD'),files:manifest},null,2));
const checked=cp.spawnSync(process.execPath,['C:/noie/mobile/node_modules/typescript/bin/tsc','--noEmit'],{cwd:path.join(root,'product/mobile'),encoding:'utf8',timeout:120000,windowsHide:true});
fs.writeFileSync(path.join(root,'TYPESCRIPT.json'),JSON.stringify({exit:checked.status,stdout:checked.stdout,stderr:checked.stderr},null,2));console.log(checked.stdout);console.log('TypeScript',checked.status);
if(checked.status)process.exit(1);
const build=cp.spawnSync(process.execPath,[path.join(root,'build_web.cjs')],{env:{...process.env,EXPO_PUBLIC_DAILY_API_ORIGIN:daily,EXPO_PUBLIC_GP24_API_ORIGIN:daily},encoding:'utf8',timeout:180000,windowsHide:true});
fs.writeFileSync(path.join(root,'BUILD.log'),build.stdout+'\n'+build.stderr);console.log(build.stdout);process.exitCode=build.status||0;
