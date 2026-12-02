import { randomUUID, digestStringAsync, CryptoDigestAlgorithm } from "expo-crypto";
import { getAuthSessionGeneration } from "../auth/authSession";
import { getValidAuthSession } from "../auth/supabaseAuth";
import { environmentFetch as fetch, environmentEndpoint } from "../constants/runtimeEnvironment";
import { progressOrigin } from "./goalProgressApi";

export type DailyConsentAction = {
  action_id: string; user_id: string; confirmation_id: string; status: string;
  confirmation_status: string; arguments: { summary: string; category: string | null };
  daily_confirmation: {
    prompt: string; summary: string; category: string | null; message_id: string;
    source_text?: string; preview_digest: string; expires_at: string;
  };
};

export const newDailyConsentRequestId = randomUUID;

// Existing authenticated Action endpoints; no production URL fallback or automatic replay.
export function createDailyConsentClient(generation: number, configuredOrigin = environmentEndpoint("daily", process.env.EXPO_PUBLIC_DAILY_API_ORIGIN)) {
  async function send<T>(path: string, body?: unknown): Promise<T> {
    const origin = progressOrigin(configuredOrigin);
    const active = () => getAuthSessionGeneration() === generation;
    if (!active()) throw new Error("계정이 변경됐습니다.");
    const session = await getValidAuthSession();
    if (!active() || !session) throw new Error("로그인이 필요합니다.");
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 15000);
    try {
      const response = await fetch(origin + path, {
        method: body === undefined ? "GET" : "POST", signal: controller.signal,
        headers: { "Content-Type": "application/json", Authorization: `Bearer ${session.accessToken}` },
        ...(body === undefined ? {} : { body: JSON.stringify(body) }),
      });
      if (!active() || !response.ok) throw new Error("저장 상태를 다시 확인해 주세요.");
      const value = await response.json();
      if (!active()) throw new Error("계정이 변경됐습니다.");
      return value as T;
    } finally { clearTimeout(timer); }
  }
  const path = (a: DailyConsentAction) => "/agent/actions/" + encodeURIComponent(a.action_id);
  async function current(a: DailyConsentAction) {
    const value = await send<DailyConsentAction>(path(a) + "?user_id=" + encodeURIComponent(a.user_id));
    if (value.user_id !== a.user_id || value.action_id !== a.action_id || value.confirmation_id !== a.confirmation_id ||
        value.daily_confirmation?.preview_digest !== a.daily_confirmation.preview_digest) {
      throw new Error("내용을 다시 확인해 주세요.");
    }
    return value;
  }
  return {
    async prepare(requestId: string, source: { conversationId: string; messageId: string }, summary: string) {
      const account = await send<{ user_id: string }>("/account");
      const idempotency_key = await digestStringAsync(CryptoDigestAlgorithm.SHA256, `noie-tool-action:${requestId}:record_daily_trace`);
      const values = await send<DailyConsentAction[]>("/agent/actions/plan", {
        user_id: account.user_id, conversation_id: source.conversationId, message_id: source.messageId,
        plans: [{ action_id: requestId, action_type: "daily_life", intent: "record_daily_trace", tool_name: "record_daily_trace",
          mode: "record", status: "ready", confidence: 1, requires_confirmation: false, confirmation_status: "not_required",
          confirmation_id: null, execution_order: 1, idempotency_key, implemented: true, can_execute: false,
          policy_messages: [], arguments: { summary, category: null } }],
      });
      const a = values[0];
      if (!a?.daily_confirmation || a.daily_confirmation.message_id !== source.messageId ||
          a.daily_confirmation.summary !== summary || !a.daily_confirmation.source_text || a.status !== "pending_confirmation") {
        throw new Error("확인할 저장 대상을 불러오지 못했어요.");
      }
      return a; // Preparation is never approval or execution.
    },
    async confirmAndExecute(reviewed: DailyConsentAction) {
      let a = await current(reviewed);
      if (a.status === "completed") return { action: a, executor_called: false };
      if (a.status === "pending_confirmation") a = await send<DailyConsentAction>(path(a) + "/confirm", {
        user_id: a.user_id, confirmation_id: a.confirmation_id, preview_digest: reviewed.daily_confirmation.preview_digest,
      });
      if (!["ready", "failed"].includes(a.status) || a.confirmation_status !== "confirmed") throw new Error("저장 승인이 필요합니다.");
      const result = await send<{ action: DailyConsentAction; executor_called: boolean }>(path(a) + "/execute", { user_id: a.user_id });
      if (result.action.status !== "completed") throw new Error("저장하지 못했어요. 내용을 다시 확인해 주세요.");
      return result;
    },
    async decline(reviewed: DailyConsentAction) {
      const a = await current(reviewed);
      if (a.status === "rejected") return;
      if (a.status !== "pending_confirmation") throw new Error("저장 상태를 다시 확인해 주세요.");
      await send(path(a) + "/reject", { user_id: a.user_id, confirmation_id: a.confirmation_id });
    },
  };
}
