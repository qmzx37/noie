import { randomUUID, digestStringAsync, CryptoDigestAlgorithm } from "expo-crypto";
import { getAuthSessionGeneration } from "../auth/authSession";
import { getValidAuthSession } from "../auth/supabaseAuth";
import { environmentFetch as fetch, environmentEndpoint } from "../constants/runtimeEnvironment";
import { progressOrigin } from "./goalProgressApi";
import type { ChatSession, DailyTraceItem } from "./types";

type Source = { conversationId: string; messageId: string; reply: string; sessionId: string };
type Action = { action_id: string; user_id: string; conversation_id: string; message_id: string;
  tool_name: string; status: string; confirmation_status: string; requires_confirmation: boolean;
  arguments: { summary: string; category: null }; result?: { data?: { daily_event_id?: string } } };
type Daily = { id: string; user_id: string; conversation_id: string; message_id: string; summary: string };
type Persist = (item: DailyTraceItem) => Promise<void>;
export type ReviewedDailyRecord = {
  recordId: string; ownerId: string; sessionId: string; conversationId: string; messageId: string;
  fingerprint: string; date: string; title: string; createdAt: string; time?: string;
};

function boundSource(item: DailyTraceItem, sessions: ChatSession[]): Source {
  if (item.type !== "record" || item.memoryType !== "daily_context" || !item.sourceMessageId ||
      !item.originalText || item.originalText.length > 200) throw new Error("원문을 다시 확인해 주세요.");
  const matches = sessions.flatMap(session => session.messages
    .filter(message => message.id === item.sourceMessageId).map(message => ({ session, message })));
  if (matches.length !== 1) throw new Error("원문을 다시 확인해 주세요.");
  const { session, message } = matches[0];
  const source = message.dailyBackendSource;
  if (message.role !== "assistant" || message.dailyTraceStatus !== "added" || !source?.messageId ||
      !source.conversationId || session.backendConversationId !== source.conversationId ||
      message.analysis?.input !== item.originalText || !message.reply || message.proposalView) {
    throw new Error("원문을 다시 확인해 주세요.");
  }
  return { ...source, reply: message.reply, sessionId: session.id };
}

export function resolveLocalDailyRecord(id: string, items: DailyTraceItem[], sessions: ChatSession[]) {
  const matches = items.filter(item => item.id === id);
  if (matches.length !== 1) throw new Error("기록 대상을 확인해 주세요.");
  const item = matches[0];
  const source = boundSource(item, sessions);
  return { item, sessionId: source.sessionId };
}

export function localDailyFingerprint(item: DailyTraceItem, sessions: ChatSession[]) {
  return JSON.stringify({ id: item.id, sourceMessageId: item.sourceMessageId, originalText: item.originalText,
    date: item.date, title: item.title, time: item.time, createdAt: item.createdAt, source: boundSource(item, sessions) });
}

// This client never runs from hydration/render and never retries a write automatically.
export function createLocalDailyClient(generation: number, configuredOrigin = environmentEndpoint("daily", process.env.EXPO_PUBLIC_DAILY_API_ORIGIN)) {
  const active = () => {
    if (getAuthSessionGeneration() !== generation) throw new Error("계정이 변경됐습니다.");
  };
  async function send<T>(path: string, body?: unknown): Promise<T> {
    active();
    const session = await getValidAuthSession(); active();
    if (!session) throw new Error("로그인이 필요합니다.");
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 15000);
    try {
      const response = await fetch(progressOrigin(configuredOrigin) + path, {
        method: body === undefined ? "GET" : "POST", signal: controller.signal,
        headers: { "Content-Type": "application/json", Authorization: `Bearer ${session.accessToken}` },
        ...(body === undefined ? {} : { body: JSON.stringify(body) }),
      });
      active();
      if (!response.ok) throw new Error("서버 기록 상태를 다시 확인해 주세요.");
      const value = await response.json(); active(); return value as T;
    } finally { clearTimeout(timer); }
  }
  async function display(source: Source) {
    const value = await send<{ state: string; content_role: string; conversation_id: string; message_id: string; reply: string }>(
      "/recommendations/display?conversation_id=" + encodeURIComponent(source.conversationId) + "&message_id=" + encodeURIComponent(source.messageId));
    if (value.state !== "allowed" || value.content_role !== "response" || value.message_id !== source.messageId ||
        value.conversation_id !== source.conversationId || value.reply !== source.reply) throw new Error("원문을 다시 확인해 주세요.");
  }
  function checkAction(a: Action, item: DailyTraceItem, owner: string, source: Source) {
    if (a.action_id !== item.serverDaily?.requestId || a.user_id !== owner || a.message_id !== source.messageId ||
        a.conversation_id !== source.conversationId || a.tool_name !== "record_daily_trace" || a.requires_confirmation ||
        a.confirmation_status !== "not_required" || a.arguments?.summary !== item.originalText || a.arguments.category !== null ||
        !["ready", "failed", "completed"].includes(a.status)) throw new Error("저장 대상을 다시 확인해 주세요.");
  }
  type History = Array<{ id: string; conversation_id: string; user_id: string; role: string; content: string }>;
  function checkHistory(history: History, source: Source, owner: string, item: DailyTraceItem) {
    const matches = history.filter(row => row.id === source.messageId);
    if (matches.length !== 1 || matches[0].user_id !== owner || matches[0].role !== "user" ||
        matches[0].conversation_id !== source.conversationId || matches[0].content !== item.originalText) throw new Error("원문이 일치하지 않습니다.");
  }
  async function checkBehavior(source: Source) {
    const behavior = await send<{ source_message_id: string; reason: string; behaviors: Array<{ status: string; evidence: { evidence_ref: string } }> }>(
      "/messages/" + encodeURIComponent(source.messageId) + "/behavior");
    if (behavior.source_message_id !== source.messageId || behavior.reason !== "recognized" || !behavior.behaviors.length ||
        behavior.behaviors.some(row => row.status !== "performed" || row.evidence.evidence_ref !== source.messageId)) throw new Error("수행 보고를 다시 확인해 주세요.");
  }
  return {
    async reviewList(items: DailyTraceItem[], sessions: ChatSession[], sessionId: string): Promise<ReviewedDailyRecord[]> {
      const current = sessions.filter(session => session.id === sessionId);
      if (current.length !== 1 || !current[0].backendConversationId) return [];
      const conversationId = current[0].backendConversationId;
      const candidates = items.filter(item => {
        try {
          const target = resolveLocalDailyRecord(item.id, items, sessions);
          return target.sessionId === sessionId && items.filter(row => row.sourceMessageId === item.sourceMessageId).length === 1 &&
            boundSource(item, sessions).conversationId === conversationId && !!item.title.trim() && !!item.date &&
            Number.isFinite(new Date(item.createdAt).getTime());
        } catch { return false; }
      }).slice(0, 20);
      if (!candidates.length) return [];
      const account = await send<{ user_id: string }>("/account");
      if (!account.user_id) throw new Error("계정을 확인해 주세요.");
      let history: History | undefined;
      const reviewed: ReviewedDailyRecord[] = [];
      for (const item of candidates) {
        try {
          const source = boundSource(item, sessions);
          await display(source);
          history ??= await send<History>("/conversations/" + encodeURIComponent(conversationId) + "/messages");
          checkHistory(history, source, account.user_id, item); await checkBehavior(source);
          if (item.serverDaily && (item.serverDaily.ownerId !== account.user_id || item.serverDaily.messageId !== source.messageId ||
              item.serverDaily.conversationId !== conversationId)) continue;
          reviewed.push({ recordId: item.id, ownerId: account.user_id, sessionId, conversationId, messageId: source.messageId,
            fingerprint: localDailyFingerprint(item, sessions), date: item.date, title: item.title, time: item.time, createdAt: item.createdAt });
        } catch { active(); }
      }
      active(); return reviewed;
    },
    async save(item: DailyTraceItem, sessions: ChatSession[], persist: Persist, explicitChoice: boolean, expected?: ReviewedDailyRecord) {
      if (!explicitChoice) throw new Error("명시적인 서버 저장 선택이 필요합니다.");
      active();
      const source = boundSource(item, sessions);
      if (expected && (expected.recordId !== item.id || expected.sessionId !== source.sessionId ||
          expected.messageId !== source.messageId || expected.conversationId !== source.conversationId ||
          expected.fingerprint !== localDailyFingerprint(item, sessions))) throw new Error("목록을 다시 확인해 주세요.");
      const account = await send<{ user_id: string }>("/account");
      if (!account.user_id) throw new Error("계정을 확인해 주세요.");
      if (expected && expected.ownerId !== account.user_id) throw new Error("계정이 변경됐습니다.");
      await display(source);
      // Existing owner-only history is used by exact UUID, never text/order as a lookup key.
      const history = await send<Array<{ id: string; conversation_id: string; user_id: string; role: string; content: string }>>(
        "/conversations/" + encodeURIComponent(source.conversationId) + "/messages");
      checkHistory(history, source, account.user_id, item); await checkBehavior(source);
      const previous = item.serverDaily;
      if (previous && (previous.ownerId !== account.user_id || previous.messageId !== source.messageId ||
          previous.conversationId !== source.conversationId)) throw new Error("저장 대상이 변경됐습니다.");
      let pending: DailyTraceItem = { ...item, serverDaily: previous ?? {
        requestId: randomUUID(), ownerId: account.user_id, conversationId: source.conversationId,
        messageId: source.messageId, status: "pending",
      } };
      active(); await persist(pending); active(); // Durable request identity precedes the first write.
      const requestId = pending.serverDaily!.requestId;
      const idempotency_key = await digestStringAsync(CryptoDigestAlgorithm.SHA256, `noie-tool-action:${requestId}:record_daily_trace`);
      const plans = await send<Action[]>("/agent/actions/plan", {
        user_id: account.user_id, conversation_id: source.conversationId, message_id: source.messageId,
        plans: [{ action_id: requestId, action_type: "daily_life", intent: "record_daily_trace", tool_name: "record_daily_trace",
          mode: "record", status: "ready", confidence: 1, requires_confirmation: false, confirmation_status: "not_required",
          confirmation_id: null, execution_order: 1, idempotency_key, implemented: true, can_execute: false,
          policy_messages: [], arguments: { summary: item.originalText, category: null } }],
      });
      if (plans.length !== 1) throw new Error("저장 대상을 다시 확인해 주세요.");
      checkAction(plans[0], pending, account.user_id, source);
      await display(source); // Completed request hash detects a source changed before registration.
      const result = await send<{ action: Action }>("/agent/actions/" + encodeURIComponent(requestId) + "/execute", { user_id: account.user_id });
      checkAction(result.action, pending, account.user_id, source);
      const dailyId = result.action.result?.data?.daily_event_id;
      if (result.action.status !== "completed" || !dailyId) throw new Error("저장하지 못했어요. 다시 확인해 주세요.");
      const daily = await send<Daily>("/daily-life-events/" + encodeURIComponent(dailyId) + "?user_id=" + encodeURIComponent(account.user_id));
      if (daily.id !== dailyId || daily.user_id !== account.user_id || daily.message_id !== source.messageId ||
          daily.conversation_id !== source.conversationId || daily.summary !== item.originalText) throw new Error("저장 결과를 다시 확인해 주세요.");
      pending = { ...pending, serverDaily: { ...pending.serverDaily!, status: "linked", dailyId } };
      active(); await persist(pending); active(); return pending;
    },
  };
}
