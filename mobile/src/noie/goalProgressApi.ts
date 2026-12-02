import { getAuthSessionGeneration } from "../auth/authSession";
import { getValidAuthSession } from "../auth/supabaseAuth";
import { environmentFetch as fetch, environmentEndpoint } from "../constants/runtimeEnvironment";

export type Definition = { target_quantity: string; unit: string; period_start: string; period_end: string; timezone: string };
export type ProgressEffect = { kind: string; [key: string]: unknown };
export type ProgressView = {
  status: string; reported_total?: string | null; reported_state?: string | null;
  quantity_progress?: { percent: string | null } | null; evidence_status?: string; needs_review?: boolean;
  contributions?: { root_event_id: string; event_id: string; daily_life_event_id: string; performed_on: string; quantity: string; link_id: string }[];
};
export type CardReview = {
  request_id: string; goal_id: string; daily_id: string; card_digest: string;
  link_action_id?: string | null; existing_link_id?: string | null;
  progress: null | {
    goal_statement: string; before_quantity: string | null; after_quantity: string | null;
    before_state: string | null; after_state: string | null; evidence_status: string;
    arguments: { effects: ProgressEffect[]; definition: Definition | null; completion_choice: string | null; unlink_link_id: string | null };
    records: { summary: string | null; performed_on: string; unit: string | null; before_quantity: string | null; after_quantity: string | null; redacted: boolean }[];
  };
};
export type CardResult = {
  definition?: Definition | null;
  state?: string; review?: CardReview; review_redacted?: boolean; current: ProgressView | null;
  confirmation_digest?: string; receipt_is_historical?: boolean;
  link_status?: string | null; progress_domain_committed?: boolean | null;
  steps?: { action_id: string; tool: string; status: string; attempt_count: number }[];
};
export type Targets = { goals: { id: string; label: string }[]; dailies: { id: string; label: string }[] };
export type CardDraft = {
  request_id: string; goal_id: string; daily_id: string; effects: ProgressEffect[];
  definition?: Definition; completion_choice?: string; unlink_link_id?: string;
};

export class ProgressRequestError extends Error {
  constructor(public readonly status: number, public readonly code?: string) { super("진행 요청을 완료하지 못했습니다."); }
}

export function progressOrigin(value: string | undefined): string {
  if (!value) throw new Error("격리된 진행 API 주소가 설정되지 않았습니다.");
  const url = new URL(value);
  const local = url.hostname === "localhost" || url.hostname === "127.0.0.1";
  const parts = url.hostname.split(".").map(Number);
  const privateIP = parts.length === 4 && parts.every((p) => Number.isInteger(p) && p >= 0 && p <= 255) &&
    (parts[0] === 10 || (parts[0] === 192 && parts[1] === 168) || (parts[0] === 172 && parts[1] >= 16 && parts[1] <= 31));
  if (url.username || url.password || url.pathname !== "/" || url.search || url.hash ||
      !(local && (url.protocol === "http:" || url.protocol === "https:") || privateIP && url.protocol === "https:")) {
    throw new Error("격리된 진행 API 주소를 확인해 주세요.");
  }
  return url.origin;
}

// 기존 인증 세션을 재사용하지만 쓰기 요청은 401/시간 초과에도 자동 재전송하지 않습니다.
export function createProgressCardClient(generation: number, configuredOrigin = environmentEndpoint("gp24", process.env.EXPO_PUBLIC_GP24_API_ORIGIN)) {
  async function send<T>(path: string, body?: unknown): Promise<T> {
    const origin = progressOrigin(configuredOrigin); // 운영 API_BASE_URL fallback 없음.
    const active = () => getAuthSessionGeneration() === generation;
    if (!active()) throw new Error("계정이 변경됐습니다. 다시 열어 주세요.");
    const session = await getValidAuthSession();
    if (!active() || !session) throw new Error("로그인이 필요합니다.");
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 15000);
    try {
      const response = await fetch(origin + "/agent/goal-progress" + path, {
        method: body === undefined ? "GET" : "POST", signal: controller.signal,
        headers: { "Content-Type": "application/json", Authorization: `Bearer ${session.accessToken}` },
        ...(body === undefined ? {} : { body: JSON.stringify(body) }),
      });
      if (!active()) throw new Error("계정이 변경됐습니다.");
      if (!response.ok) {
        const value = await response.json().catch(() => null);
        const allowed = ["card_request_rejected", "reconfirm_required", "card_display_changed", "card_request_changed", "card_confirmation_changed",
          "completion_choice_required", "completion_choice_mismatch"];
        throw new ProgressRequestError(response.status, allowed.includes(value?.detail) ? value.detail : undefined);
      }
      const result = await response.json();
      if (!active()) throw new Error("계정이 변경됐습니다.");
      return result as T;
    } finally { clearTimeout(timer); }
  }
  return {
    targets: () => send<Targets>("/targets"),
    goal: (id: string) => send<{ current: ProgressView; definition: Definition | null }>("/goals/" + encodeURIComponent(id)),
    preview: (draft: CardDraft) => send<CardResult>("/preview", draft),
    prepare: (review: CardReview) => send<CardResult>("/cards", review),
    get: (id: string) => send<CardResult>("/cards/" + encodeURIComponent(id)),
    confirm: (id: string, card_digest: string, confirmation_digest: string) => send<CardResult>(
      "/cards/" + encodeURIComponent(id) + "/confirm-execute", { card_digest, confirmation_digest }),
    retry: (id: string, card_digest: string) => send<CardResult>("/cards/" + encodeURIComponent(id) + "/retry", { card_digest }),
    cancel: (id: string, card_digest: string) => send<CardResult>("/cards/" + encodeURIComponent(id) + "/cancel", { card_digest }),
  };
}
