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
export const isResultLookup = (text: string) => /^이전\s*요청\s*결과를?\s*확인(?:해\s*줘|해주세요)[.!?。]?$/u.test(text.trim());

// Local fields identify a lookup, never execution authority. The server revalidates the sealed result.
export function pendingResultTarget(session: ChatSession, namespace: string): ChatMessage | undefined {
  const candidates = session.messages.filter(message => {
    const pending = message.pendingChat;
    if (message.role !== "assistant" || !pending || pending.accountNamespace !== namespace || pending.sessionId !== session.id ||
      !/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(pending.requestId) ||
      (pending.conversationId && pending.conversationId !== session.backendConversationId)) return false;
    return session.messages.some(source => source.role === "user" && source.id === pending.userMessageId &&
      source.text === pending.originalText && source.createdAt === pending.createdAt);
  });
  return candidates.length === 1 ? candidates[0] : undefined;
}
