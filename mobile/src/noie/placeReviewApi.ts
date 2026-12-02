import { getAuthSessionGeneration } from "../auth/authSession";
import { getValidAuthSession } from "../auth/supabaseAuth";
import { environmentFetch as fetch, environmentEndpoint } from "../constants/runtimeEnvironment";
import { progressOrigin } from "./goalProgressApi";

export type PlaceSource = { conversationId: string; messageId: string };
export type PlaceOperation = "link" | "create_identity" | "add_alias" | "set_primary" | "correct_report" | "change_preference" | "withdraw";
export type PlaceCandidate = { identity_id: string; revision: number; alias_id: string; label: string; source_label: string; target_digest: string };
export type PlaceReport = {
  id: string; place_name: string; kind: "visit" | "context" | "preference"; preference: "like" | "dislike" | null;
  original_message_id: string; original_text: string; current_text: string; record_digest: string;
  report_revision: number; link_revision: number; state: "active" | "withdrawn";
  identity: { id: string; label: string; revision: number; target_digest: string;
    aliases: { id: string; label: string; primary: boolean }[] } | null;
};
export type PlaceReview = {
  version: "place-review-v1"; action_id: string; user_id: string; conversation_id: string; message_id: string;
  confirmation_id: string; status: string; state: string; preview_digest?: string; expires_at?: string;
  record?: PlaceReport; before?: PlaceReport | null; after?: { operation: PlaceOperation; label?: string; identity_id?: string;
    report?: { place_name: string; preference: string | null } }; request_text?: string; scope?: string;
};
export type PlaceContext = { version: "place-review-v1"; user_id: string; conversation_id: string;
  message_id: string; reports: PlaceReport[]; actions: PlaceReview[] };
export type PlaceReviewInput = {
  version: "place-review-v1"; origin_message_id: string; place_event_id: string; expected_event_digest: string;
  operation: PlaceOperation; identity_id?: string; expected_target_digest?: string; alias?: string; alias_id?: string;
  replacement?: { place_name: string; kind: PlaceReport["kind"]; preference: "like" | "dislike" | null;
    occurred_at: null; report_spans: { statement: { start: number; end: number }; target: { start: number; end: number };
      purpose: { start: number; end: number } | null } | null };
};
type PlaceAction = { action_id: string; user_id: string; conversation_id: string; message_id: string;
  confirmation_id: string; status: string; confirmation_status: string; tool_name: string; place_review: PlaceReview | null };

export function replacementFromInput(report: PlaceReport, statement: string, target: string, purpose: string, preference: "like" | "dislike"): NonNullable<PlaceReviewInput["replacement"]> {
  // App.sendMessage와 같은 wire text를 기준으로 원문 구간을 계산합니다.
  statement = statement.trim(); target = target.trim(); purpose = purpose.trim();
  const span = (value: string) => {
    const start = statement.indexOf(value);
    if (!value || start < 0 || start !== statement.lastIndexOf(value)) throw new Error("원문에서 대상 표현을 한 번만 명확히 지정해 주세요.");
    return { start: Array.from(statement.slice(0, start)).length, end: Array.from(statement.slice(0, start) + value).length };
  };
  const targetSpan = span(target);
  return { place_name: target, kind: report.kind, preference: report.kind === "preference" ? preference : null,
    occurred_at: null, report_spans: report.kind === "context" ? null : {
      statement: { start: 0, end: Array.from(statement).length }, target: targetSpan, purpose: purpose ? span(purpose) : null } };
}

export class PlaceReviewError extends Error {
  constructor(readonly status: number) { super(status === 409 ? "내용이나 승인 기한이 바뀌었어요. 다시 확인해 주세요." :
    "처리 결과를 확인하지 못했어요. 자동으로 다시 실행하지 않아요."); }
}

export function createPlaceReviewClient(generation: number, configuredOrigin = environmentEndpoint("daily", process.env.EXPO_PUBLIC_DAILY_API_ORIGIN)) {
  const active = () => generation === getAuthSessionGeneration();
  async function send<T>(path: string, body?: unknown): Promise<T> {
    const origin = progressOrigin(configuredOrigin);
    if (!active()) throw new PlaceReviewError(401);
    const session = await getValidAuthSession();
    if (!active() || !session) throw new PlaceReviewError(401);
    const controller = new AbortController(); const timer = setTimeout(() => controller.abort(), 15000);
    try {
      const response = await fetch(origin + path, { method: body === undefined ? "GET" : "POST",
        signal: controller.signal, headers: { "Content-Type": "application/json", Authorization: `Bearer ${session.accessToken}` },
        ...(body === undefined ? {} : { body: JSON.stringify(body) }) });
      if (!active() || !response.ok) throw new PlaceReviewError(active() ? response.status : 401);
      const result = await response.json();
      if (!active()) throw new PlaceReviewError(401);
      return result;
    } finally { clearTimeout(timer); }
  }
  const path = (review: PlaceReview) => "/agent/actions/" + encodeURIComponent(review.action_id);
  async function current(review: PlaceReview) {
    const action = await send<PlaceAction>(path(review) + "?user_id=" + encodeURIComponent(review.user_id));
    const fresh = action.place_review;
    if (action.tool_name !== "manage_place_memory" || !fresh || action.action_id !== review.action_id ||
      action.user_id !== review.user_id || action.conversation_id !== review.conversation_id || action.message_id !== review.message_id ||
      action.confirmation_id !== review.confirmation_id || fresh.state === "unavailable" || fresh.state === "expired" ||
      (fresh.state !== "rejected" && (!fresh.preview_digest || fresh.preview_digest !== review.preview_digest))) throw new PlaceReviewError(409);
    return action;
  }
  return {
    async context(source: PlaceSource) {
      const value = await send<PlaceContext>(`/place-events/chat-review?conversation_id=${encodeURIComponent(source.conversationId)}&message_id=${encodeURIComponent(source.messageId)}`);
      if (value.version !== "place-review-v1" || value.conversation_id !== source.conversationId || value.message_id !== source.messageId ||
          !Array.isArray(value.reports) || !Array.isArray(value.actions)) throw new PlaceReviewError(409);
      return value;
    },
    async candidates(source: PlaceSource, report: PlaceReport, query: string) {
      const value = await send<{ place_event_id: string; request_message_id: string; candidates: PlaceCandidate[] }>(
        `/place-events/${encodeURIComponent(report.id)}/identity-candidates`, { request_message_id: source.messageId, query });
      if (value.place_event_id !== report.id || value.request_message_id !== source.messageId) throw new PlaceReviewError(409);
      return value.candidates;
    },
    async approve(review: PlaceReview) {
      let a = await current(review);
      if (a.status === "completed") return a;
      if (a.status === "pending_confirmation") {
        await send(path(review) + "/confirm", { user_id: review.user_id, confirmation_id: review.confirmation_id,
          preview_digest: review.preview_digest });
        a = await current(review);
      }
      if (!["ready", "failed"].includes(a.status) || a.confirmation_status !== "confirmed") throw new PlaceReviewError(409);
      const result = await send<{ action: PlaceAction }>(path(review) + "/execute", { user_id: review.user_id });
      if (result.action.action_id !== review.action_id || result.action.user_id !== review.user_id || result.action.status !== "completed") throw new PlaceReviewError(409);
      return current(review);
    },
    async decline(review: PlaceReview) {
      const a = await current(review);
      if (a.status === "rejected") return;
      if (a.status !== "pending_confirmation") throw new PlaceReviewError(409);
      await send(path(review) + "/reject", { user_id: review.user_id, confirmation_id: review.confirmation_id });
    },
  };
}
