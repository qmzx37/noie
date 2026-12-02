// Keep existing VM fixtures on their original environment without changing Assertions.
module.exports = function legacyRuntime(fetch) {
  const fs = require('node:fs'), path = require('node:path'), vm = require('node:vm');
  const ts = require('typescript'), module = { exports: {} };
  const source = fs.readFileSync(path.join(__dirname, '../src/constants/runtimeEnvironment.ts'), 'utf8');
  const code = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS,
    target: ts.ScriptTarget.ES2020, esModuleInterop: true } }).outputText;
  vm.runInNewContext(code, { module, exports: module.exports, fetch, URL, AbortController, setTimeout, clearTimeout,
    require: id => id === 'expo-constants' ? require('./legacyManifest.cjs') : require('../integrationConfig') });
  return module.exports;
};
