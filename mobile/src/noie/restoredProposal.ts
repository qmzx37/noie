import { readProposalView } from "./proposalView";
import type { ChatMessage, ChatSession } from "./types";

export type ProposalSource = { conversationId: string; messageId: string };
export type ProposalDisplay = { state: "pending" | "restricted" | "unavailable" } | { state: "allowed"; reply: string; contentRole?: "proposal" | "response" };
export type RestoredViews = { sessionId: string; visit?: object; values: Record<string, ProposalDisplay> };

export function proposalSourceKey(message: ChatMessage): string | undefined {
  const source = message.dailyBackendSource;
  if (message.role !== "assistant" || !source ||
      typeof source.conversationId !== "string" || typeof source.messageId !== "string") return undefined;
  return `${source.conversationId}:${source.messageId}`;
}

export function restoredProposalKeys(sessions: ChatSession[]): Set<string> {
  return new Set(sessions.flatMap(s => s.messages.flatMap(m => {
    const key = proposalSourceKey(m); return key ? [key] : [];
  })));
}

export function projectRestoredSession(session: ChatSession | undefined, keys: Set<string>, views: RestoredViews, visit: object): ChatSession | undefined {
  if (!session) return session;
  return { ...session, messages: session.messages.map(message => {
    const key = proposalSourceKey(message);
    if (!key || !keys.has(key)) return message; // ID 없는 legacy는 이번 정책 대상이 아닙니다.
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
