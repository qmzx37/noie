import { API_BASE_URL } from "../constants/appConstants";
import { randomUUID } from "expo-crypto";
import { ChatConnectionError, fetchChatWithAuth, readChatJson } from "../auth/chatAuthFetch";
import { scheduleCompletionError } from "./scheduleCompletionError";
import type { ScheduleChatInput } from "./scheduleChat";
import type {
  ChatApiResponse,
  ExtractDailyTraceResponse,
  GenerateTitleResponse,
  ProjectCheckpoint,
} from "./types";

export type NoieChatHistoryMessage = {
  id?: string;
  role: "user" | "assistant";
  content: string;
};

export class ChatPermissionError extends Error {
  constructor() {
    super("이 요청에 접근할 권한이 없습니다.");
    this.name = "ChatPermissionError";
  }
}

export async function requestChatReply(
  text: string,
  messages: NoieChatHistoryMessage[],
  options?: { conversationId?: string; schedule?: ScheduleChatInput; placeDialogueRef?: string; objectDialogueRef?: string;
    onPrepared?: (requestId: string) => Promise<void> }
) {
  // 한 번 만든 UUID는 이 HTTP 요청 본문에 고정되어 네트워크 재전송에도 재사용됩니다.
  const requestId = randomUUID();
  if (options?.onPrepared) await options.onPrepared(requestId);
  // 공통 Bearer/401 처리를 사용하며 body는 한 번만 생성합니다.
  const response = await fetchChatWithAuth(
    `${API_BASE_URL}/chat`,
    JSON.stringify({
      text,
      messages,
      request_id: requestId,
      ...(options?.conversationId ? { conversation_id: options.conversationId } : {}),
      ...(options?.schedule ? { schedule: options.schedule } : {}),
      ...(options?.placeDialogueRef ? { place_dialogue_ref: options.placeDialogueRef } : {}),
      ...(options?.objectDialogueRef ? { object_dialogue_ref: options.objectDialogueRef } : {}),
    })
  );

  if (!response.ok) {
    if (response.status === 403) throw new ChatPermissionError();
    if (response.status === 503) {
      const value = await readChatJson(response).catch(error => {
        if (error instanceof SyntaxError) return null;
        throw error;
      });
      const failure = scheduleCompletionError(response.status, value);
      if (failure) throw failure;
    }
    throw new ChatConnectionError(response.status >= 500 ? "service" : "conflict");
  }

  return (await readChatJson(response)) as ChatApiResponse;
}

export async function recoverChatReply(requestId: string): Promise<ChatApiResponse> {
  if (!/^[0-9a-f-]{36}$/i.test(requestId)) throw new ChatConnectionError("conflict");
  const response = await fetchChatWithAuth(`${API_BASE_URL}/chat/requests/${requestId}/recover`, "{}");
  if (!response.ok) {
    if (response.status === 403) throw new ChatPermissionError();
    throw new ChatConnectionError(response.status >= 500 ? "service" : "conflict");
  }
  const data = await readChatJson(response) as ChatApiResponse;
  if (data.request_id !== requestId || !data.conversation_id || !data.user_message_id || typeof data.reply !== "string") {
    throw new ChatConnectionError("conflict");
  }
  return data;
}

export async function requestProjectChatReply({
  text,
  messages,
  projectName,
  projectGoal,
  projectId,
  projectNextAction,
  projectStatus,
  latestCheckpoint,
  onPrepared,
}: {
  text: string;
  messages: NoieChatHistoryMessage[];
  projectId: string;
  projectName: string;
  projectGoal: string;
  projectNextAction?: string | null;
  projectStatus?: string | null;
  latestCheckpoint?: ProjectCheckpoint | null;
  onPrepared?: (requestId: string) => Promise<void>;
}) {
  const requestId = randomUUID();
  if (onPrepared) await onPrepared(requestId);
  // 프로젝트 필드를 그대로 유지하고 재시도에도 같은 request_id/body를 사용합니다.
  const response = await fetchChatWithAuth(
    `${API_BASE_URL}/chat`,
    JSON.stringify({
      text,
      messages,
      request_id: requestId,
      is_project: true,
      project_id: projectId,
      project_name: projectName,
      project_goal: projectGoal,
      project_next_action: projectNextAction ?? null,
      project_status: projectStatus ?? null,
      latest_checkpoint: latestCheckpoint ?? null,
    })
  );

  if (!response.ok) {
    throw new ChatConnectionError(response.status >= 500 ? "service" : "conflict");
  }

  return (await readChatJson(response)) as ChatApiResponse;
}

export async function extractDailyTraceCandidate(
  text: string,
  currentDate: string
) {
  // 채팅과 동일한 인증/refresh 경계를 사용하고 재시도에도 원래 body를 유지합니다.
  const response = await fetchChatWithAuth(
    `${API_BASE_URL}/extract-daily-trace`,
    JSON.stringify({
      text,
      current_date: currentDate,
    })
  );

  if (!response.ok) {
    return null;
  }

  return (await readChatJson(response)) as ExtractDailyTraceResponse;
}

export async function generateTitle(text: string) {
  // 제목 요청도 같은 인증 helper를 사용합니다. 제목/fallback 응답 처리는 유지합니다.
  const response = await fetchChatWithAuth(
    `${API_BASE_URL}/generate-title`,
    JSON.stringify({ text })
  );

  if (!response.ok) {
    throw new Error(`제목 API 응답 오류: ${response.status}`);
  }

  return (await readChatJson(response)) as GenerateTitleResponse;
}
