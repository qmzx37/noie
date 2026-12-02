import { getAuthSessionGeneration } from "../auth/authSession";
import { getValidAuthSession } from "../auth/supabaseAuth";
import { API_BASE_URL } from "../constants/appConstants";
import { environmentFetch as fetch } from "../constants/runtimeEnvironment";
import type { ProposalSource, ProposalDisplay } from "./restoredProposal";

export function createProposalDisplayReader(generation: number, origin = API_BASE_URL) {
  return async (source: ProposalSource): Promise<ProposalDisplay> => {
    const active = () => getAuthSessionGeneration() === generation;
    const session = await getValidAuthSession();
    if (!active() || !session) throw new Error("표시 상태를 확인하지 못했습니다.");
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 15000);
    try {
      const response = await fetch(`${origin}/recommendations/display?conversation_id=${encodeURIComponent(source.conversationId)}&message_id=${encodeURIComponent(source.messageId)}`, {
        headers: { Authorization: `Bearer ${session.accessToken}` }, signal: controller.signal,
      });
      if (!active() || !response.ok) throw new Error("표시 상태를 확인하지 못했습니다.");
      const value = await response.json();
      if (!active() || value?.conversation_id !== source.conversationId || value?.message_id !== source.messageId) {
        throw new Error("표시할 대상을 확인하지 못했습니다.");
      }
      if (value.state === "restricted" && value.reply === null) return { state: "restricted" };
      if (value.state === "allowed" && typeof value.reply === "string" && value.reply.length &&
          (value.content_role === undefined || value.content_role === "proposal" || value.content_role === "response")) {
        return { state: "allowed", reply: value.reply, contentRole: value.content_role };
      }
      throw new Error("표시 상태를 확인하지 못했습니다.");
    } finally { clearTimeout(timer); }
  };
}
