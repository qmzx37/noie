// 저장된 작업 상태 알림은 채팅 성공 응답이나 일정 재실행이 아닙니다.
export class ScheduleCompletionError extends Error {
  readonly operationStatus: "COMPLETED" | "UNKNOWN";
  readonly actionId?: string;

  constructor(status: "COMPLETED" | "UNKNOWN", actionId?: string) {
    super(status === "COMPLETED"
      ? "승인한 일정 변경은 저장됐어요. 답변 저장에 실패했지만 일정을 다시 실행할 필요는 없어요."
      : "일정의 저장 상태를 확인하지 못했어요. 다시 실행하기 전에 작업 상태를 확인해 주세요.");
    this.name = "ScheduleCompletionError";
    this.operationStatus = status;
    this.actionId = actionId;
  }
}

export function scheduleCompletionError(httpStatus: number, body: unknown): ScheduleCompletionError | null {
  if (httpStatus !== 503 || !body || typeof body !== "object" || !("detail" in body)) return null;
  const detail = body.detail;
  if (!detail || typeof detail !== "object" || !("version" in detail) ||
      detail.version !== "schedule-completion-v1" || !("code" in detail) ||
      detail.code !== "SCHEDULE_RESPONSE_UNAVAILABLE" || !("assistant_response_saved" in detail) ||
      (detail.assistant_response_saved !== false && detail.assistant_response_saved !== null) || !("automatic_execution_retry" in detail) ||
      detail.automatic_execution_retry !== false || !("operation_status" in detail)) return null;
  const id = "action_id" in detail && typeof detail.action_id === "string" &&
    /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(detail.action_id)
    ? detail.action_id : undefined;
  if (detail.operation_status === "COMPLETED" && detail.assistant_response_saved === false && id && "result" in detail &&
      detail.result && typeof detail.result === "object" && "outcome" in detail.result &&
      typeof detail.result.outcome === "string" &&
      ["schedule_created", "schedule_updated", "schedule_cancelled", "schedule_series_applied"].includes(detail.result.outcome)) {
    return new ScheduleCompletionError("COMPLETED", id);
  }
  if (detail.operation_status === "UNKNOWN") return new ScheduleCompletionError("UNKNOWN", id);
  return null;
}
