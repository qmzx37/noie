import { randomUUID, digestStringAsync, CryptoDigestAlgorithm } from "expo-crypto";
import { getAuthSessionGeneration } from "../auth/authSession";
import { getValidAuthSession } from "../auth/supabaseAuth";
import { environmentFetch as fetch, environmentEndpoint } from "../constants/runtimeEnvironment";
import { progressOrigin } from "./goalProgressApi";
import type { DailyTraceItem } from "./types";

export type DailyRecord = {
  id: string; user_id: string; summary: string; category: string | null;
  created_at: string; revision_id: string | null; revision_sequence: number;
  revision_digest: string; revision_state: "active";
};
type Arguments = { daily_life_event_id: string; operation: "correct" | "withdraw";
  expected_revision_id: string | null; expected_digest: string; summary: string | null; category: string | null };
export type DailyRevisionReview = {
  action_id: string; user_id: string; confirmation_id: string; status: string;
  confirmation_status: string; tool_name: string; arguments: Arguments;
  daily_revision_review: { daily_life_event_id: string; operation: "correct" | "withdraw";
    summary: string | null; category: string | null; preview_digest: string; expires_at: string; user_input_source?: boolean };
};
type ServerAction = Omit<DailyRevisionReview, "arguments" | "daily_revision_review"> & {
  arguments: null; daily_revision_review: DailyRevisionReview["daily_revision_review"] | null;
};
const uuid = (v: unknown): v is string => typeof v === "string" && /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(v);
const hash = (v: unknown): v is string => typeof v === "string" && /^[0-9a-f]{64}$/.test(v);
export class DailyRevisionRequestError extends Error {
  constructor(public readonly status = 0, public readonly sourceRequired = false) { super("기록 상태를 확인하지 못했어요. 다시 불러와 주세요."); }
}

// Local notes/plans are not server revisions. Known server-source copies and
// legacy sensitive copies must never become a fallback for hidden server data.
export function visibleLocalDailyTraces(items: DailyTraceItem[]) {
  return items.filter(item => item.memoryType !== "sensitive_event" && !(item.type === "record" && uuid(item.sourceMessageId)));
}

export function createDailyRevisionClient(generation: number, configuredOrigin = environmentEndpoint("daily", process.env.EXPO_PUBLIC_DAILY_API_ORIGIN)) {
  const controllers = new Set<AbortController>();
  let disposed = false, accountPromise: Promise<string> | undefined, listPromise: Promise<DailyRecord[]> | undefined;
  const active = () => !disposed && generation === getAuthSessionGeneration();
  async function send<T>(path: string, body?: unknown): Promise<T> {
    const origin = progressOrigin(configuredOrigin); // Same restricted origin contract; no production fallback.
    if (!active()) throw new DailyRevisionRequestError();
    const session = await getValidAuthSession();
    if (!active() || !session) throw new DailyRevisionRequestError(401);
    const controller = new AbortController(); controllers.add(controller);
    const timer = setTimeout(() => controller.abort(), 15000);
    try {
      const response = await fetch(origin + path, { method: body === undefined ? "GET" : "POST", signal: controller.signal,
        headers: { "Content-Type": "application/json", Authorization: `Bearer ${session.accessToken}` },
        ...(body === undefined ? {} : { body: JSON.stringify(body) }) });
      if (!active()) throw new DailyRevisionRequestError();
      // Do not expose server errors or raw sensitive text in the UI.
      if (!response.ok) {
        const value = await response.json().catch(() => null);
        throw new DailyRevisionRequestError(response.status, response.status === 409 && value?.detail === "daily_sensitive_source_required");
      }
      const value = await response.json();
      if (!active()) throw new DailyRevisionRequestError();
      return value as T;
    } catch (error) {
      throw error instanceof DailyRevisionRequestError ? error : new DailyRevisionRequestError();
    } finally { clearTimeout(timer); controllers.delete(controller); }
  }
  function owner() {
    if (!accountPromise) accountPromise = send<{ user_id: string }>("/account").then(a => {
      if (!uuid(a.user_id)) throw new DailyRevisionRequestError(); return a.user_id;
    }).catch(error => { accountPromise = undefined; throw error; });
    return accountPromise;
  }
  function record(value: DailyRecord, user: string): DailyRecord {
    if (!value || !uuid(value.id) || value.user_id !== user || value.revision_state !== "active" ||
        !hash(value.revision_digest) || !Number.isInteger(value.revision_sequence) || value.revision_sequence < 0 ||
        (value.revision_sequence === 0 ? value.revision_id !== null : !uuid(value.revision_id)) ||
        typeof value.summary !== "string" || !value.summary.trim() || value.summary.length > 200 ||
        !(value.category === null || typeof value.category === "string" && value.category.length <= 50) ||
        !Number.isFinite(Date.parse(value.created_at))) throw new DailyRevisionRequestError();
    return { id: value.id, user_id: user, summary: value.summary, category: value.category, created_at: value.created_at,
      revision_id: value.revision_id, revision_sequence: value.revision_sequence, revision_digest: value.revision_digest, revision_state: "active" };
  }
  async function get(id: string) {
    if (!uuid(id)) throw new DailyRevisionRequestError();
    const user = await owner();
    return record(await send<DailyRecord>("/daily-life-events/" + id + "?user_id=" + user), user);
  }
  function identity(a: ServerAction, user: string, id: string) {
    if (a?.user_id !== user || a.action_id !== id || !uuid(a.confirmation_id) || a.tool_name !== "revise_daily_life_event" || a.arguments !== null)
      throw new DailyRevisionRequestError();
    return a;
  }
  function review(a: ServerAction, user: string, id: string, args: Arguments): DailyRevisionReview {
    identity(a, user, id);
    const r = a?.daily_revision_review;
    if (!r || !hash(r.preview_digest) || r.daily_life_event_id !== args.daily_life_event_id ||
        r.operation !== args.operation || r.summary !== args.summary || r.category !== args.category ||
        !Number.isFinite(Date.parse(r.expires_at))) throw new DailyRevisionRequestError();
    return { ...a, arguments: args, daily_revision_review: r };
  }
  return {
    generation, active,
    dispose() { disposed = true; controllers.forEach(c => c.abort()); controllers.clear(); },
    get,
    list(): Promise<DailyRecord[]> {
      if (!listPromise) listPromise = owner().then(async user => {
        const rows = await send<DailyRecord[]>("/users/" + user + "/daily-life-events?limit=30");
        if (!Array.isArray(rows) || rows.length > 30) throw new DailyRevisionRequestError();
        const result = rows.map(row => record(row, user));
        if (new Set(result.map(row => row.id)).size !== result.length) throw new DailyRevisionRequestError();
        return result;
      }).finally(() => { listPromise = undefined; });
      return listPromise;
    },
    async prepare(selected: DailyRecord, operation: "correct" | "withdraw", summary: string, requestId = randomUUID(), inputText?: string) {
      if (!uuid(requestId)) throw new DailyRevisionRequestError();
      const current = await get(selected.id);
      if (current.user_id !== selected.user_id || current.revision_id !== selected.revision_id ||
          current.revision_digest !== selected.revision_digest) throw new DailyRevisionRequestError(409);
      const args: Arguments = { daily_life_event_id: current.id, operation, expected_revision_id: current.revision_id,
        expected_digest: current.revision_digest, summary: operation === "correct" ? (inputText === undefined ? summary.trim() : summary) : null,
        category: operation === "correct" ? current.category : null };
      if (operation === "correct" && (!args.summary || args.summary.length > 200)) throw new DailyRevisionRequestError();
      if (inputText !== undefined && (operation !== "correct" || inputText !== args.summary)) throw new DailyRevisionRequestError();
      const key = await digestStringAsync(CryptoDigestAlgorithm.SHA256, `noie-tool-action:${requestId}:revise_daily_life_event`);
      const rows = await send<ServerAction[]>("/agent/actions/plan", { user_id: current.user_id,
        ...(inputText === undefined ? {} : { daily_revision_input: inputText }), plans: [{
        action_id: requestId, action_type: "daily_life", intent: "revise_daily_life_event", tool_name: "revise_daily_life_event",
        mode: "execute", status: "pending_confirmation", confidence: 1, requires_confirmation: true, confirmation_status: "pending",
        confirmation_id: null, execution_order: 1, idempotency_key: key, implemented: true, can_execute: false,
        policy_messages: [], arguments: args }] });
      if (!Array.isArray(rows) || rows.length !== 1) throw new DailyRevisionRequestError();
      const a = review(rows[0], current.user_id, requestId, args);
      if (inputText !== undefined && a.daily_revision_review.user_input_source !== true) throw new DailyRevisionRequestError();
      if (a.status !== "pending_confirmation" || a.confirmation_status !== "pending" || Date.parse(a.daily_revision_review.expires_at) <= Date.now())
        throw new DailyRevisionRequestError(409);
      return a;
    },
    async confirm(reviewed: DailyRevisionReview): Promise<"COMPLETED" | "HISTORICAL" | "UNKNOWN"> {
      const user = await owner();
      let a = identity(await send<ServerAction>("/agent/actions/" + reviewed.action_id + "?user_id=" + user), user, reviewed.action_id);
      if (a.confirmation_id !== reviewed.confirmation_id)
        throw new DailyRevisionRequestError(409);
      if (a.status === "completed") return "HISTORICAL"; // Current records still require a separate read.
      if (Date.parse(reviewed.daily_revision_review.expires_at) <= Date.now()) throw new DailyRevisionRequestError(409);
      if (a.status === "pending_confirmation") a = identity(await send<ServerAction>("/agent/actions/" + a.action_id + "/confirm", {
        user_id: user, confirmation_id: reviewed.confirmation_id, preview_digest: reviewed.daily_revision_review.preview_digest,
      }), user, reviewed.action_id);
      if (a.confirmation_id !== reviewed.confirmation_id) throw new DailyRevisionRequestError(409);
      if (a.status !== "ready" || a.confirmation_status !== "confirmed") return "UNKNOWN";
      const result = await send<{ action: ServerAction; fenced?: boolean }>("/agent/actions/" + a.action_id + "/execute", { user_id: user });
      const done = identity(result.action, user, reviewed.action_id);
      if (done.confirmation_id !== reviewed.confirmation_id) throw new DailyRevisionRequestError(409);
      return done.status === "completed" && !result.fenced ? "COMPLETED" : "UNKNOWN";
    },
    async decline(reviewed: DailyRevisionReview) {
      const user = await owner();
      const a = identity(await send<ServerAction>("/agent/actions/" + reviewed.action_id + "?user_id=" + user), user, reviewed.action_id);
      if (a.confirmation_id !== reviewed.confirmation_id) throw new DailyRevisionRequestError(409);
      if (a.status === "rejected") return;
      if (a.status !== "pending_confirmation") throw new DailyRevisionRequestError(409);
      const rejected = identity(await send<ServerAction>("/agent/actions/" + a.action_id + "/reject", {
        user_id: user, confirmation_id: reviewed.confirmation_id,
      }), user, reviewed.action_id);
      if (rejected.status !== "rejected" || rejected.confirmation_id !== reviewed.confirmation_id) throw new DailyRevisionRequestError();
    },
  };
}
