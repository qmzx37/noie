import { readProposalView } from "./proposalView";
import type { ChatMessage, ChatSession, NoieProjectMessage } from "./types";
import { PENDING_CHAT_NOTICE } from "./pendingChat";

export type ProposalSource = { conversationId: string; messageId: string };
export type ProposalDisplay = { state: "pending" | "restricted" | "unavailable" } | { state: "allowed"; reply: string; contentRole?: "proposal" | "response" };
export type RestoredViews = { sessionId: string; visit?: object; values: Record<string, ProposalDisplay> };

function legacyProposalKey(sessionId: string, message: ChatMessage): string | undefined {
  const sourceId = message.dailyBackendSource?.messageId;
  if (message.role !== "assistant" || !readProposalView(message.proposalView) ||
      (typeof sourceId === "string" && sourceId.trim().length > 0)) return undefined;
  // 로컬 복원 대상을 식별할 뿐, 서버 출처를 추정하는 키가 아닙니다.
  return `legacy-proposal:${JSON.stringify([sessionId, message.id])}`;
}

function unreferencedResponseKey(sessionId: string, message: ChatMessage): string | undefined {
  const sourceId = message.dailyBackendSource?.messageId;
  if (message.role !== "assistant" || readProposalView(message.proposalView) ||
      (typeof sourceId === "string" && sourceId.trim().length > 0)) return undefined;
  return `unreferenced-response:${JSON.stringify([sessionId, message.id])}`;
}

export function proposalSourceKey(message: ChatMessage): string | undefined {
  const source = message.dailyBackendSource;
  if (message.role !== "assistant" || !source ||
      typeof source.conversationId !== "string" || typeof source.messageId !== "string") return undefined;
  return `${source.conversationId}:${source.messageId}`;
}

export function restoredProposalKeys(sessions: ChatSession[]): Set<string> {
  return new Set(sessions.flatMap(s => s.messages.flatMap(m => {
    const key = legacyProposalKey(s.id, m) ?? unreferencedResponseKey(s.id, m) ?? proposalSourceKey(m); return key ? [key] : [];
  })));
}

export function projectRestoredSession(session: ChatSession | undefined, keys: Set<string>, views: RestoredViews, visit: object): ChatSession | undefined {
  if (!session) return session;
  return { ...session, messages: session.messages.map(message => {
    if (message.role === "assistant" && (message.pendingChat || message.isLoading) &&
        keys.has(unreferencedResponseKey(session.id, message) ?? "")) return {
      ...message, text: PENDING_CHAT_NOTICE, reply: undefined, isLoading: false, error: PENDING_CHAT_NOTICE,
      proposalDisplay: undefined, analysis: undefined, schedule: undefined, dailyTraceStatus: undefined,
    };
    const legacyKey = legacyProposalKey(session.id, message);
    if (legacyKey && keys.has(legacyKey)) return { ...message, proposalDisplay: "legacy_unbound" };
    const unreferencedKey = unreferencedResponseKey(session.id, message);
    if (unreferencedKey && keys.has(unreferencedKey)) return { ...message, proposalDisplay: "unreferenced" };
    const key = proposalSourceKey(message);
    if (!key || !keys.has(key)) return message;
    const view = views.sessionId === session.id && views.visit === visit ? views.values[key] : undefined;
    if (view?.state === "allowed") return { ...message, proposalDisplay: undefined,
      proposalView: view.contentRole === "response" ? undefined : view.contentRole === "proposal"
        ? readProposalView({ content_role: "proposal", activity_evidence: "not_established_by_this_proposal", execution_authority: "none" })
        : message.proposalView, text: view.reply, reply: view.reply };
    return { ...message, proposalDisplay: view?.state ?? "pending" };
  }) };
}

export async function readRestoredProposals(session: ChatSession, keys: Set<string>, read: (source: ProposalSource) => Promise<ProposalDisplay>): Promise<RestoredViews> {
  const sources = new Map<string, ProposalSource>();
  for (const message of session.messages) {
    const key = proposalSourceKey(message);
    if (key && keys.has(key)) sources.set(key, message.dailyBackendSource!);
  }
  const values: Record<string, ProposalDisplay> = {};
  await Promise.all([...sources].map(async ([key, source]) => {
    try { values[key] = await read(source); } catch { values[key] = { state: "unavailable" }; }
  }));
  return { sessionId: session.id, values };
}

export function projectSourceSession(projectId: string, messages: NoieProjectMessage[]): ChatSession {
  return { id: projectId, title: "", createdAt: "", updatedAt: "", messages: messages.filter(m => m.projectId === projectId)
    .map(m => ({ ...m, text: m.content })) };
}
export function projectRestoredProject(session: ChatSession, messages: NoieProjectMessage[], keys: Set<string>, views: RestoredViews, visit: object): NoieProjectMessage[] {
  const projected = projectRestoredSession(session, keys, views, visit)!;
  const originals = new Map(messages.filter(message => message.projectId === session.id).map(message => [message.id, message]));
  return projected.messages.map((value, i) => {
    const original = originals.get(session.messages[i].id)!;
    const notice = value.proposalDisplay === "pending" ? "이전 응답의 현재 근거를 확인하고 있어요."
      : value.proposalDisplay === "restricted" ? "현재 근거로 표시할 수 없는 이전 응답이에요."
      : value.proposalDisplay === "unavailable" ? "이전 응답을 서버에서 확인하지 못했어요."
      : value.proposalDisplay ? "이전 응답의 출처를 확인할 수 없어 표시를 보류했어요." : value.error;
    return notice ? { ...original, content: notice, error: undefined, isLoading: false, stateSummary: undefined, emotionAdminView: undefined }
      : { ...original, content: value.text };
  });
}
