const base = require("./app.json").expo;
const { fromEnvironment, TEST_APP_ID, TEST_SLUG } = require("./integrationConfig");
module.exports = () => {
  const environment = fromEnvironment(process.env);
  if (environment.mode === "legacy") return { ...base, extra: { ...base.extra, noieEnvironment: environment } };
  return { ...base, name: "NOIE Integration Test", slug: TEST_SLUG, scheme: TEST_SLUG,
    ios: { ...base.ios, bundleIdentifier: TEST_APP_ID, supportsTablet: false,
      infoPlist: { NSLocalNetworkUsageDescription: "합성 테스트용 로컬 NOIE 서버에 연결합니다.",
        NSAppTransportSecurity: { NSAllowsArbitraryLoads: false, NSExceptionDomains: {} } } },
    android: { ...base.android, package: TEST_APP_ID }, updates: { enabled: false },
    extra: { noieEnvironment: environment } };
};
