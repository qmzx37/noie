const { spawnSync } = require("node:child_process");
process.env.NOIE_APP_VARIANT = "integration";
process.env.EXPO_OFFLINE = "1";
process.env.EXPO_NO_DOTENV = "1";
try {
  require("../integrationConfig").fromEnvironment(process.env);
} catch {
  console.error("Integration settings incomplete; no server started.");
  process.exit(1);
}
try { require.resolve("expo-dev-client"); } catch {
  console.error("A compatible isolated development build is required; no installation or server started.");
  process.exit(1);
}
const result = spawnSync(process.execPath, [require.resolve("expo/bin/cli"), "start", "--dev-client", "--offline", "--lan"],
  { stdio: "inherit", env: process.env });
process.exit(result.status ?? 1);
