const fs = require('node:fs');
const prior = 'C:/Users/qmzx3/AppData/Local/Temp/noie-h12-bundles-20261130-1/prepare.cjs';
const source = fs.readFileSync(prior, 'utf8').replace(
  "subject='C:/Users/qmzx3/noie-worktrees/h12-transition-20261130'",
  "subject='C:/Users/qmzx3/noie-worktrees/ad-integration-20261130'");
if (!source.includes("subject='C:/Users/qmzx3/noie-worktrees/ad-integration-20261130'")) throw new Error('source binding failed');
process.argv[2] = 'web-current';
new Function('require', '__dirname', source)(require, __dirname);
