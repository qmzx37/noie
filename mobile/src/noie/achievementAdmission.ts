import type { ChatApiResponse, ChatMessage, MemorySavePolicy } from "./types";
import { getMemoryPolicyForRoute, type NoieSaveRoutingResult } from "./memoryLogic";

type RoutedMessage = Pick<ChatMessage, "analysis" | "dailyBackendSource" | "dailyMemoryPolicy"> & {
  saveRoutingResult?: NoieSaveRoutingResult;
};

export function canOfferAchievement(message: RoutedMessage): boolean {
  const route = message.saveRoutingResult;
  // Routine records have their own quantity/target confirmation contract.
  if (route?.route === "routine_record" ||
      (message.dailyMemoryPolicy?.type !== "achievement" &&
       !["achievement", "completed_action", "completed_project"].includes(route?.route ?? ""))) return true;
  const decision = message.analysis?.save_decision;
  const source = message.dailyBackendSource;
  return Boolean(typeof source?.conversationId === "string" && source.conversationId.trim() &&
    typeof source.messageId === "string" && source.messageId.trim() &&
    route?.originalText && message.analysis?.input === route.originalText &&
    decision?.memoryType === "achievement" && decision.intentCategory === "completed_achievement" &&
    decision.eventTense === "past" && decision.savePolicy === "ask" &&
    decision.uiType === "trace_confirm" && decision.userActionRequired === true &&
    decision.shouldStore === true && decision.selfRelevance === "direct" &&
    (decision.subjectScope === "self" || decision.subjectScope === "shared") &&
    Array.isArray(decision.saveTargets) &&
    decision.saveTargets.some(target => target === "daily_piece" || target === "daily_trace"));
}

export function restrictAchievementRoute(route: NoieSaveRoutingResult, input: {
  text: string; policy: MemorySavePolicy; response: ChatApiResponse;
}): NoieSaveRoutingResult {
  const response = input.response;
  const allowed = input.text === route.originalText && canOfferAchievement({
    analysis: response.analysis ?? undefined, saveRoutingResult: route,
    dailyMemoryPolicy: getMemoryPolicyForRoute(input.policy, route),
    dailyBackendSource: response.conversation_id && response.user_message_id
      ? { conversationId: response.conversation_id, messageId: response.user_message_id } : undefined,
  });
  return allowed ? route : { route: "none", title: "", originalText: input.text,
    normalizedText: route.normalizedText, confidence: 1, reason: "원문에 결속된 완료 보고 확인 없음" };
}
