import type { ProposalView } from "./types";

export function readProposalView(value: unknown): ProposalView | undefined {
  if (!value || typeof value !== "object" || Array.isArray(value)) return undefined;
  const view = value as Record<string, unknown>;
  if (Object.keys(view).length !== 3 || view.content_role !== "proposal" ||
      view.activity_evidence !== "not_established_by_this_proposal" || view.execution_authority !== "none") {
    return undefined;
  }
  return { content_role: "proposal", activity_evidence: "not_established_by_this_proposal", execution_authority: "none" };
}

export function proposalViewForReply(reply: string, response: { reply: string; proposal_view?: unknown }): ProposalView | undefined {
  return reply === response.reply ? readProposalView(response.proposal_view) : undefined;
}
