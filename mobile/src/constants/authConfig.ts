// 모바일에는 공개 publishable key만 설정합니다. 비밀키나 service_role key는 넣지 않습니다.
// 실제 프로젝트 URL과 sb_publishable_... 값을 확인한 뒤 직접 설정하세요.
// 이 공개 설정 파일은 실제 사용자 로그인/연결된 계정 확인을 마친 canary에서만 설정합니다.
import { environmentEndpoint, runtimeEnvironment } from "./runtimeEnvironment";
export const SUPABASE_URL = environmentEndpoint("auth", "https://mbfkdxwqvzmptdchcnxe.supabase.co")!;
export const SUPABASE_PUBLISHABLE_KEY = runtimeEnvironment.mode === "integration"
  ? runtimeEnvironment.publishableKey! : "sb_publishable_Cqb0TfMderKdhlZop-Lm5g_PQbtYruJ";
