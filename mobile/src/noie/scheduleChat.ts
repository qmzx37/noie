export type SchedulePhase = "ROUTE" | "SUBMIT" | "APPROVE";

export type ScheduleChatInput = {
  phase: SchedulePhase;
  flow_id: string;
  origin_message_id: string;
  state?: Record<string, unknown>;
  answers?: Record<string, unknown>;
  candidate?: Record<string, unknown>;
  preview_digest?: string;
  approval?: { action_id: string; confirmation_id: string; preview_digest: string };
};

export type ScheduleChatResult = {
  version: "schedule-chat-v1";
  status: "NEEDS_CLARIFICATION" | "PREVIEW_READY" | "BLOCKED" | "READ_ONLY" | "MENTION" |
    "PENDING_APPROVAL" | "EXECUTED" | "FAILED" | "REJECTED" | "NOT_SUPPORTED" | "UNAVAILABLE";
  intent: string;
  flow_id?: string | null;
  origin_message_id?: string | null;
  origin_timezone_name?: string | null;
  questions: string[];
  interpretation?: {
    state?: Record<string, unknown>;
    candidate?: Record<string, unknown>;
    preview?: { preview_digest: string; [key: string]: unknown };
    options?: Record<string, unknown>[];
    [key: string]: unknown;
  } | null;
  action?: { action_id?: string; confirmation_id?: string; preview_digest?: string; [key: string]: unknown } | null;
};

export function scheduleTurn(result: ScheduleChatResult | undefined, phase: SchedulePhase,
  answers?: Record<string, unknown>): ScheduleChatInput | undefined {
  if (!result || result.version !== "schedule-chat-v1" || !result.flow_id || !result.origin_message_id) return;
  const identity = { phase, flow_id: result.flow_id, origin_message_id: result.origin_message_id };
  if (phase === "ROUTE" && result.status === "NEEDS_CLARIFICATION" && result.interpretation?.state) {
    return { ...identity, state: result.interpretation.state, ...(answers ? { answers } : {}) };
  }
  if (phase === "SUBMIT" && result.status === "PREVIEW_READY" && result.interpretation?.candidate && result.interpretation.preview?.preview_digest) {
    return { ...identity, candidate: result.interpretation.candidate, preview_digest: result.interpretation.preview.preview_digest };
  }
  const action = result.action;
  if (phase === "APPROVE" && result.status === "PENDING_APPROVAL" && action?.action_id && action.confirmation_id && action.preview_digest) {
    return { ...identity, approval: { action_id: action.action_id, confirmation_id: action.confirmation_id, preview_digest: action.preview_digest } };
  }
}

export function scheduleOption(option: Record<string, unknown>): Record<string, unknown> | undefined {
  if ((option.kind === "single" || option.kind === "series") && typeof option.id === "string" && typeof option.revision === "number") {
    return { target_id: option.id, target_kind: option.kind, target_revision: option.revision };
  }
  if (option.kind === "occurrence" && typeof option.series_id === "string" && typeof option.occurrence_id === "string" && typeof option.occurrence_index === "number") {
    return { target_id: option.series_id, target_kind: "series", occurrence_id: option.occurrence_id, occurrence_index: option.occurrence_index };
  }
}
