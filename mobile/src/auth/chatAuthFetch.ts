import { clearAuthSession, getAuthSessionGeneration, getAuthSessionRevision, loadAuthSession } from "./authSession";
import { getValidAuthSession, LOGIN_REQUIRED_MESSAGE, refreshAuthSession } from "./supabaseAuth";
import { environmentFetch as fetch } from "../constants/runtimeEnvironment";

// 인증이 필요한 POST에서 재사용합니다. 고정 body/세대 검사/한 번의 401 재시도를 유지합니다.
// 기존 이름을 유지하여 두 /chat 경로의 request_id 재사용 계약을 바꾸지 않습니다.
export class ChatConnectionError extends Error {
  constructor(public readonly kind: "offline" | "unreachable" | "timeout" | "service" | "conflict") {
    super(kind === "offline" ? "네트워크 연결이 없어요. 요청의 서버 처리 여부는 확인하지 못했어요."
      : kind === "timeout" ? "응답 대기 시간이 지났어요. 서버 처리 결과는 아직 확인되지 않았어요."
      : kind === "service" ? "서버가 요청을 마치지 못했어요. 이미 저장된 결과가 있는지는 별도로 확인해야 해요."
      : kind === "conflict" ? "현재 요청이나 근거를 확인할 수 없어 결과 표시를 보류했어요."
      : "서버에 연결하지 못했어요. 네트워크와 서버 상태를 구분해 확인해 주세요.");
    this.name = "ChatConnectionError";
  }
}
const responseRequests = new WeakMap<Response, { generation: number; controller: AbortController }>();

export async function fetchChatWithAuth(url: string, body: string, options?: { timeoutMs?: number }): Promise<Response> {
  const controller = new AbortController();
  let expired = false;
  let timer: ReturnType<typeof setTimeout>;
  const deadline = new Promise<never>((_, reject) => {
    timer = setTimeout(() => { expired = true; controller.abort(); reject(new ChatConnectionError("timeout")); }, options?.timeoutMs ?? 60000);
  });
  const generation = getAuthSessionGeneration();
  const check = () => {
    if (expired) throw new ChatConnectionError("timeout");
    if (getAuthSessionGeneration() !== generation) throw new Error(LOGIN_REQUIRED_MESSAGE);
  };
  const perform = async () => {
  const session = await getValidAuthSession();
  check();
  const send = async (token: string | null) => {
    check();
    const response = await fetch(url, {
    method: "POST", headers: { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}) }, body,
    signal: controller.signal,
  });
    check();
    responseRequests.set(response, { generation, controller });
    return response;
  };
  const response = await send(session?.accessToken ?? null);
  if (response.status !== 401) return response;
  // 로그아웃/다른 계정 로그인 후 늦게 도착한 401을 새 계정으로 재전송하지 않습니다.
  if (getAuthSessionGeneration() !== generation || !session) throw new Error(LOGIN_REQUIRED_MESSAGE);
  const current = await loadAuthSession();
  if (!current || getAuthSessionGeneration() !== generation) throw new Error(LOGIN_REQUIRED_MESSAGE);
  // 다른 동시 요청이 이미 refresh했다면 회전된 토큰을 재사용하고 refresh를 중복 실행하지 않습니다.
  const refreshed = current.accessToken !== session.accessToken ? current : await refreshAuthSession(current);
  if (getAuthSessionGeneration() !== generation) throw new Error(LOGIN_REQUIRED_MESSAGE);
  const retryRevision = getAuthSessionRevision();
  const retry = await send(refreshed.accessToken); // 한 번만 재전송하고 반복 401은 로그인으로 돌아갑니다.
  if (retry.status === 401) {
    try { await clearAuthSession(retryRevision); } catch { /* 안전한 메시지만 반환합니다. */ }
    throw new Error(LOGIN_REQUIRED_MESSAGE);
  }
  return retry;
  };
  try { return await Promise.race([perform(), deadline]); }
  catch (error) {
    if (expired) throw new ChatConnectionError("timeout");
    if (error instanceof TypeError) {
      const service = error.name === "AuthConnectionError" && (error as TypeError & { kind?: string }).kind === "service";
      throw new ChatConnectionError(service ? "service"
        : typeof navigator !== "undefined" && navigator.onLine === false ? "offline" : "unreachable");
    }
    throw error;
  } finally { clearTimeout(timer!); }
}

// Header receipt is not completion: body parsing also has a deadline and an account fence.
export async function readChatJson(response: Response, timeoutMs = 60000): Promise<unknown> {
  const request = responseRequests.get(response);
  const generation = request?.generation ?? getAuthSessionGeneration();
  let timer: ReturnType<typeof setTimeout>;
  try {
    const data = await Promise.race([response.json(), new Promise<never>((_, reject) => {
      timer = setTimeout(() => { request?.controller.abort(); reject(new ChatConnectionError("timeout")); }, timeoutMs);
    })]);
    if (generation !== getAuthSessionGeneration()) throw new Error(LOGIN_REQUIRED_MESSAGE);
    return data;
  } finally { clearTimeout(timer!); }
}
