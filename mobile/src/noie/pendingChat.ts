import type { ChatMessage, ChatSession } from "./types";

export type PendingChat = {
  requestId: string;
  accountNamespace: string;
  sessionId: string;
  userMessageId: string;
  originalText: string;
  createdAt: string;
  conversationId?: string;
};
export const PENDING_CHAT_NOTICE = "서버 처리 결과가 확인되지 않았어요. 연결 후 ‘이전 요청 결과를 확인해줘’라고 요청할 수 있어요. 자동으로 다시 전송하지 않아요.";
const LOOKUP = /^(?:(\d+)번\s*)?이전\s*요청\s*결과를?\s*확인(?:해\s*줘|해주세요)[.!?。]?$/u;
export const isResultLookup = (text: string) => LOOKUP.test(text.trim());

// Local fields identify a lookup, never execution authority. The server revalidates the sealed result.
export function pendingResultCandidates(session: ChatSession, namespace: string): ChatMessage[] {
  return session.messages.filter(message => {
    const pending = message.pendingChat;
    if (message.role !== "assistant" || !pending || pending.accountNamespace !== namespace || pending.sessionId !== session.id ||
      !/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(pending.requestId) ||
      (pending.conversationId && pending.conversationId !== session.backendConversationId)) return false;
    return session.messages.some(source => source.role === "user" && source.id === pending.userMessageId &&
      source.text === pending.originalText && source.createdAt === pending.createdAt);
  });
}
export function pendingResultTarget(session: ChatSession, namespace: string): ChatMessage | undefined {
  const candidates = pendingResultCandidates(session, namespace);
  return candidates.length === 1 ? candidates[0] : undefined;
}
export type ResultSelection = { namespace: string; sessionId: string; generation: number; expiresAt: number; ids: string[] };
export function selectPendingResult(session: ChatSession, namespace: string, generation: number, text: string, prior?: ResultSelection | null) {
  const match = LOOKUP.exec(text.trim());
  const candidates = pendingResultCandidates(session, namespace);
  const number = match?.[1] ? Number(match[1]) : undefined;
  const valid = prior && prior.namespace === namespace && prior.sessionId === session.id && prior.generation === generation &&
    prior.expiresAt > Date.now() && prior.ids.length === candidates.length && prior.ids.every((id, i) => candidates[i].id === id);
  const target = number === undefined ? candidates.length === 1 ? candidates[0] : undefined
    : valid && Number.isSafeInteger(number) && number > 0 ? candidates[number - 1] : undefined;
  if (target) return { target, selection: null, reply: "" };
  const reply = candidates.length ? candidates.map((message, i) => `${i + 1}번: ${message.pendingChat!.createdAt} / ${message.pendingChat!.originalText.slice(0, 80)}`).join("\n") +
    "\n확인할 요청을 ‘1번 이전 요청 결과를 확인해줘’처럼 알려 주세요. 아직 서버에 다시 전송하지 않았어요."
    : "확인할 이전 요청을 특정하지 못했어요. 자동으로 다시 전송하지 않았어요.";
  return { target: undefined, reply, selection: candidates.length ? {
    namespace, sessionId: session.id, generation, expiresAt: Date.now() + 5 * 60 * 1000, ids: candidates.map(message => message.id),
  } : null };
}
