// 기존 Expo48/Webpack 빌드 자산을 재사용하며 설치·서버·네트워크를 사용하지 않습니다.
const fs = require('node:fs'), path = require('node:path');
const root = path.resolve(__dirname, '..');
const output = path.resolve(process.env.NOIE_C_TEST_OUTPUT || '');
if (!process.env.NOIE_C_TEST_OUTPUT || !fs.statSync(path.join(output, 'results')).isDirectory()) throw Error('ISOLATED_OUTPUT_REQUIRED');
const label = process.argv[2] || 'web-build';
if (!/^[a-z0-9-]+$/.test(label)) throw Error('INVALID_BUILD_LABEL');
const work = path.join(output, label); fs.mkdirSync(work, { recursive: true });
process.env.EXPO_OFFLINE = '1'; process.env.EXPO_NO_TELEMETRY = '1'; process.env.CI = '1';
process.env.NODE_ENV = 'development'; process.env.BABEL_DISABLE_CACHE = '1';
process.env.TEMP = process.env.TMP = path.join(work, 'tmp'); fs.mkdirSync(process.env.TEMP, { recursive: true });
const deny = () => { throw Error('OFFLINE_BUILD_NETWORK_FORBIDDEN'); };
require('node:net').Socket.prototype.connect = deny; require('node:tls').connect = deny; global.fetch = deny;
const deps = path.join(root, 'node_modules');
const webpack = require('webpack'), ts = require('typescript');
const createConfig = require('@expo/webpack-config');
const origin = process.env.NOIE_GP24_TEST_ORIGIN || 'https://127.0.0.1:19443';
const parsedOrigin = new URL(origin);
if (parsedOrigin.hostname !== '127.0.0.1' || !parsedOrigin.port || parsedOrigin.origin !== origin ||
    !['http:', 'https:'].includes(parsedOrigin.protocol)) throw Error('EXACT_LOOPBACK_ORIGIN_REQUIRED');
const replacements = new Map();
for (const [file, values] of [
  ['appConstants.ts', { API_BASE_URL: origin }],
  ['authConfig.ts', { SUPABASE_URL: 'https://noie-b6-auth.invalid', SUPABASE_PUBLISHABLE_KEY: 'sb_publishable_synthetic_b6' }],
]) {
  const original = path.join(root, 'src/constants', file);
  const source = ts.createSourceFile(original, fs.readFileSync(original, 'utf8'), ts.ScriptTarget.Latest, true);
  const seen = new Set();
  const transformed = ts.transform(source, [ctx => node => {
    const visit = n => {
      if (ts.isImportDeclaration(n) && n.moduleSpecifier.text === './runtimeEnvironment') {
        return ts.factory.updateImportDeclaration(n, n.modifiers, n.importClause,
          ts.factory.createStringLiteral(path.join(root, 'src/constants/runtimeEnvironment').replaceAll('\\', '/')), n.assertClause);
      }
      if (ts.isVariableDeclaration(n) && ts.isIdentifier(n.name) && Object.hasOwn(values, n.name.text)) {
        if (seen.has(n.name.text)) throw Error('DUPLICATE_BUILD_CONSTANT'); seen.add(n.name.text);
        return ts.factory.updateVariableDeclaration(n, n.name, n.exclamationToken, n.type, ts.factory.createStringLiteral(values[n.name.text]));
      }
      return ts.visitEachChild(n, visit, ctx);
    }; return ts.visitNode(node, visit);
  }]);
  if (seen.size !== Object.keys(values).length) throw Error('BUILD_CONSTANT_NOT_FOUND');
  const replacement = path.join(work, file); fs.writeFileSync(replacement, ts.createPrinter().printFile(transformed.transformed[0])); transformed.dispose();
  replacements.set(path.resolve(original), replacement);
}
const entry = path.join(work, 'entry.tsx');
fs.writeFileSync(entry, 'import { registerRootComponent } from "expo";\nimport App from ' + JSON.stringify(path.join(root, 'App').replaceAll('\\', '/')) + ';\nregisterRootComponent(App);\n');
(async () => {
  const config = await createConfig({ projectRoot: root, mode: 'development' }, {});
  config.entry = entry; config.output.path = path.join(work, 'dist'); config.output.publicPath = '/';
  config.cache = false; config.devtool = false;
  config.resolve.modules = [deps, 'node_modules']; config.resolveLoader = { ...config.resolveLoader, modules: [deps, 'node_modules'] };
  config.resolve.plugins = (config.resolve.plugins || []).filter(p => p.constructor.name !== 'ModuleScopePlugin');
  function caches(rules) { for (const rule of rules || []) { for (const use of [].concat(rule.use || [])) {
    if (use && typeof use === 'object' && use.options && 'cacheDirectory' in use.options) use.options.cacheDirectory = false;
  } caches(rule.oneOf); caches(rule.rules); } } caches(config.module.rules);
  config.plugins.push(new webpack.DefinePlugin({ 'process.env.EXPO_PUBLIC_GP24_API_ORIGIN': JSON.stringify(origin),
    'process.env.EXPO_PUBLIC_DAILY_API_ORIGIN': JSON.stringify(origin) }));
  const HtmlPlugin = require('html-webpack-plugin');
  config.plugins = config.plugins.filter(p => p.constructor.name !== 'HtmlWebpackPlugin');
  config.plugins.push(new HtmlPlugin({ filename: 'index.html', templateContent: '<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>NOIE</title></head><body><div id="root"></div></body></html>' }));
  config.plugins.push(new webpack.NormalModuleReplacementPlugin(/constants[\\/](appConstants|authConfig)$/, resource => {
    const requested = path.resolve(resource.context, resource.request + '.ts');
    if (!replacements.has(requested)) throw Error('UNEXPECTED_BUILD_CONSTANT_ISSUER');
    resource.request = replacements.get(requested);
  }));
  const compiler = webpack(config);
  compiler.run((error, stats) => {
    const detail = stats?.toJson({ all: false, errors: true, warnings: true, assets: true });
    const assets = (detail?.assets || []).map(a => a.name).filter(name => name.endsWith('.js'));
    if (assets.some(name => path.resolve(config.output.path, name).startsWith(config.output.path + path.sep) === false)) throw Error('ASSET_OUTSIDE_OUTPUT');
    const bundle = assets.map(file => fs.readFileSync(path.join(config.output.path, file), 'utf8')).join('\n');
    const forbidden = ['noie-backend.onrender.com', 'mbfkdxwqvzmptdchcnxe.supabase.co'];
    const oldOriginsAbsent = forbidden.every(value => !bundle.includes(value));
    const result = { status: error || stats?.hasErrors() || !oldOriginsAbsent || !bundle.includes(origin) ? 'FAIL' : 'PASS',
      error: error?.message, ...detail, GP24_origin: origin, origin_present: bundle.includes(origin), production_origins_absent: oldOriginsAbsent,
      scope: 'ACTUAL_APP_OFFLINE_WEBPACK_TEST_CONSTANTS_NOT_BROWSER', HTTP_servers: 0, Native: 'NOT_RUN' };
    fs.writeFileSync(path.join(output, 'results', label + '.json'), JSON.stringify(result, null, 2), { flag: 'wx' });
    console.log(JSON.stringify({ status: result.status, errors: result.errors, origin_present: result.origin_present, production_origins_absent: oldOriginsAbsent }));
    compiler.close(() => { process.exitCode = result.status === 'PASS' ? 0 : 1; });
  });
})().catch(error => { console.error(error.message); process.exitCode = 1; });
