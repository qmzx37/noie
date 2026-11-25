import { localDailyFingerprint, resolveLocalDailyRecord, type ReviewedDailyRecord } from "./localDailyApi";
import type { ChatSession, DailyTraceItem } from "./types";

export type DailySelection = {
  generation: number; sessionId: string; conversationId: string; expiresAt: number; rows: ReviewedDailyRecord[];
};
export function localDailyChatChoice(text: string) {
  const value = text.trim();
  const selection = /^(-?\d+)번\s+서버에도\s+기록해줘[.!]?$/.exec(value);
  if (selection) return { kind: "number" as const, number: Number(selection[1]) };
  if (value === "서버에도 기록" || value.startsWith("서버에도 기록 ")) return { kind: "list" as const };
  return null;
}

export function selectedDailyRecord(selection: DailySelection | null, number: number, generation: number,
  sessionId: string, conversationId: string | undefined, items: DailyTraceItem[], sessions: ChatSession[], now = Date.now()) {
  if (!selection || selection.generation !== generation || selection.sessionId !== sessionId ||
      selection.conversationId !== conversationId || selection.expiresAt <= now || !Number.isSafeInteger(number) ||
      number < 1 || number > selection.rows.length) return null;
  const reviewed = selection.rows[number - 1];
  try {
    const target = resolveLocalDailyRecord(reviewed.recordId, items, sessions);
    if (target.sessionId !== sessionId || localDailyFingerprint(target.item, sessions) !== reviewed.fingerprint ||
        items.filter(item => item.sourceMessageId === target.item.sourceMessageId).length !== 1) return null;
    return reviewed;
  } catch { return null; }
}

export function dailySelectionReply(rows: ReviewedDailyRecord[]) {
  if (!rows.length) return "이 대화에서 서버에 연결할 기록의 원문을 확인하지 못했어요. 저장하지 않았어요.";
  return "어느 기록을 서버에도 기록할까요? '2번 서버에도 기록해줘'처럼 번호와 저장 요청을 함께 입력해 주세요.\n" + rows.map((row, index) => {
    const date = new Date(row.createdAt);
    const time = row.time || `${String(date.getHours()).padStart(2, "0")}:${String(date.getMinutes()).padStart(2, "0")}`;
    return `${index + 1}. ${row.date} ${time} · ${row.title.replace(/[\r\n]+/g, " ").slice(0, 100)}`;
  }).join("\n");
}
