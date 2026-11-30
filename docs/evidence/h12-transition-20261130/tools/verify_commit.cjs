const fs=require('node:fs'),path=require('node:path'),cp=require('node:child_process'),crypto=require('node:crypto');
const root=__dirname,subject='C:/Users/qmzx3/noie-worktrees/h12-transition-20261130';
const git=(...args)=>cp.execFileSync('git',['-C',subject,...args]);
const manifest=JSON.parse(fs.readFileSync(path.join(root,'SOURCE-verified.json'),'utf8'));
const sha=bytes=>crypto.createHash('sha256').update(bytes).digest('hex');
const files=manifest.changed_files.map(row=>{
 const working=fs.readFileSync(path.join(subject,row.path));const blob=git('show','HEAD:'+row.path);
 if(sha(working)!==row.sha256||working.toString('utf8').replace(/\r\n/g,'\n')!==blob.toString('utf8'))throw Error('COMMIT_MISMATCH:'+row.path);
 return {...row,git_blob:git('rev-parse','HEAD:'+row.path).toString().trim(),committed_matches_verified:true};
});
const result={product:git('rev-parse','HEAD').toString().trim(),verified_runtime_file_count:manifest.runtime_file_count,files};
fs.writeFileSync(path.join(root,'COMMIT-verified.json'),JSON.stringify(result,null,2));console.log(JSON.stringify({product:result.product,files:files.length,all_match:true}));
