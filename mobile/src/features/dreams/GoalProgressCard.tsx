import React, { useEffect, useRef, useState } from "react";
import { Platform, StyleSheet, Text, TextInput, TouchableOpacity, View } from "react-native";
import { randomUUID } from "expo-crypto";
import { getAuthSessionGeneration, subscribeAuthSession } from "../../auth/authSession";
import { CardDraft, CardResult, createProgressCardClient, Definition, ProgressRequestError, ProgressView, Targets } from "../../noie/goalProgressApi";

const states: Record<string, string> = {
  NOT_EXECUTED: "아직 반영하지 않았습니다.", COMPLETED: "요청한 처리를 마쳤습니다.",
  HISTORICAL_COMPLETION: "이 요청은 과거에 처리됐습니다. 현재 값과 구분해 주세요.",
  LINK_FAILED_PROGRESS_NOT_RUN: "연결하지 못했습니다. 수행량은 반영하지 않았습니다.",
  LINK_COMMITTED_FINALIZE_FAILED: "연결은 저장됐지만 처리 완료를 확인하지 못했습니다. 수행량은 아직 반영하지 않았습니다.",
  LINKED_NOT_APPLIED: "연결은 유지되지만 수행량은 반영하지 못했습니다.",
  APPLIED_FINALIZE_PENDING: "수행량은 저장됐지만 처리 완료를 확인하지 못했습니다.",
  UNKNOWN: "저장 결과를 확인하지 못했습니다. 다시 반영하기 전에 결과를 확인해 주세요.",
  CANCELLED: "남은 실행을 취소했습니다. 이미 저장된 내용은 철회하지 않았습니다.",
};
const effectNames: Record<string, string> = { configure: "수량 기준 설정", apply: "수행량 반영", revise: "수행량 정정",
  retract: "수행량 철회", reconfirm: "변경된 근거 재확인", review_definition: "목표 근거 재확인", set_state: "목표 자기 보고 상태 변경" };
const stateName = (value: string | null | undefined) => value === "completed" ? "완료했다고 보고함" :
  value === "in_progress" ? "진행 중이라고 보고함" : value === "unreported" ? "미보고" : "평가 보류";

function Command({ label, onPress, disabled = false }: { label: string; onPress: () => void; disabled?: boolean }) {
  return <TouchableOpacity accessibilityRole="button" accessibilityLabel={label} disabled={disabled} onPress={onPress}
    style={[styles.command, disabled && styles.disabled]}><Text style={styles.commandText}>{label}</Text></TouchableOpacity>;
}

// RN Web 0.18 consumes accessibilityChecked; native retains accessibilityState.
const checkedProps = (checked: boolean) => ({ accessibilityState: { checked },
  ...(Platform.OS === "web" ? { accessibilityChecked: checked } : {}) });

export function ProgressConfirmation({ result }: { result: CardResult }) {
  if (result.review_redacted || result.current?.status === "evaluation_blocked") {
    return <View><Text style={styles.warning}>근거에 접근할 수 없어 이전 카드 내용을 가렸습니다.</Text><Text style={styles.text}>현재 진행률: 평가 보류</Text></View>;
  }
  const review = result.review;
  const p = review?.progress;
  const currentPercent = result.current?.quantity_progress?.percent;
  const definition = p?.arguments.definition ?? result.definition;
  return <View style={styles.review}>
    {result.state ? <Text style={styles.warning}>{states[result.state] || states.UNKNOWN}</Text> : null}
    {p ? <>
      <Text style={styles.title}>{p.goal_statement}</Text>
      <Text style={styles.meta}>Goal {review?.goal_id} · Daily {review?.daily_id}</Text>
      {result.receipt_is_historical ? <Text style={styles.warning}>아래 승인 내용은 과거 기록이며 현재 수행량이 아닙니다.</Text> : null}
      <Text style={styles.text}>{review?.link_action_id ? "새 연결 생성" : "기존 연결 사용"}{p.arguments.unlink_link_id ? " · 수행량 전체 철회 후 연결 해제" : ""}</Text>
      {definition ? <Text style={styles.text}>목표량 {definition.target_quantity} {definition.unit} · {definition.period_start}~{definition.period_end} · {definition.timezone}</Text> : null}
      <Text style={styles.text}>검토 수행량: {p.before_quantity ?? "평가 보류"} → {p.after_quantity ?? "평가 보류"}</Text>
      {p.records.map((row, i) => <View key={i}>
        <Text style={styles.text}>{row.redacted ? "접근이 제한된 기록" : row.summary ?? "원문 연결 없음"}</Text>
        <Text style={styles.text}>{row.performed_on} · {row.before_quantity ?? "평가 보류"} → {row.after_quantity ?? "평가 보류"} {row.unit ?? ""}</Text>
      </View>)}
      {p.arguments.effects.map((effect, i) => <Text key={i} style={styles.text}>{effectNames[effect.kind] ?? effect.kind}</Text>)}
      <Text style={styles.text}>자기 보고 상태: {stateName(p.before_state)} → {stateName(p.after_state)}</Text>
      <Text style={styles.meta}>근거: {p.evidence_status} · 수행 사실의 외부 검증이 아닙니다.</Text>
      {p.arguments.completion_choice ? <Text style={styles.text}>{p.arguments.completion_choice === "keep_completed" ? "하향 정정 후에도 완료 보고 유지" : "하향 정정 후 진행 중으로 재개"}</Text> : null}
    </> : null}
    <Text style={styles.text}>현재 수행량: {result.current?.reported_total ?? "평가 보류"}</Text>
    <Text style={styles.text}>현재 수치 진행률: {currentPercent == null ? "평가 보류" : currentPercent + "%"}</Text>
    <Text style={styles.text}>현재 자기 보고 상태: {stateName(result.current?.reported_state)}</Text>
    {result.current?.evidence_status ? <Text style={styles.meta}>현재 근거: {result.current.evidence_status}</Text> : null}
  </View>;
}

function Choices({ label, value, options, choose, disabled }: { label: string; value: string; options: { id: string; label: string }[]; choose: (id: string) => void; disabled: boolean }) {
  const [open, setOpen] = useState(false);
  return <View style={styles.field}>
    <Command label={label + ": " + (options.find((o) => o.id === value)?.label ?? "선택")} disabled={disabled} onPress={() => setOpen(!open)} />
    {open ? options.map((o) => <TouchableOpacity key={o.id} accessibilityRole="radio" {...checkedProps(value === o.id)}
      disabled={disabled} onPress={() => { choose(o.id); setOpen(false); }} style={styles.option}>
      <Text style={styles.text}>{value === o.id ? "● " : "○ "}{o.label}</Text>
    </TouchableOpacity>) : null}
  </View>;
}

const modes = ["apply", "revise", "retract", "reconfirm", "set_state", "review_definition", "withdraw_unlink"];
const emptyDefinition: Definition = { target_quantity: "", unit: "page", period_start: "", period_end: "", timezone: "UTC" };

export function GoalProgressPanel({ namespace }: { namespace: string }) {
  const generation = useRef(getAuthSessionGeneration()).current;
  const client = useRef(createProgressCardClient(generation)).current;
  const alive = useRef(true); const lock = useRef(false); const epoch = useRef(0);
  const command = useRef<{ id: string; digest: string } | null>(null);
  const [busy, setBusy] = useState(false); const [message, setMessage] = useState("");
  const [targets, setTargets] = useState<Targets>({ goals: [], dailies: [] });
  const [goal, setGoal] = useState(""); const [daily, setDaily] = useState("");
  const [view, setView] = useState<ProgressView | null>(null); const [definition, setDefinition] = useState<Definition | null>(null);
  const [initial, setInitial] = useState<Definition>(emptyDefinition);
  const [mode, setMode] = useState("apply"); const [root, setRoot] = useState("");
  const [amount, setAmount] = useState(""); const [day, setDay] = useState("");
  const [performed, setPerformed] = useState(false); const [reported, setReported] = useState("unreported");
  const [stateEffect, setStateEffect] = useState("");
  const [choice, setChoice] = useState(""); const [result, setResult] = useState<CardResult | null>(null);

  const current = () => alive.current && generation === getAuthSessionGeneration();
  const erase = () => { epoch.current++; command.current = null; setResult(null); setView(null); setTargets({ goals: [], dailies: [] }); setMessage(""); };
  useEffect(() => {
    alive.current = true;
    const unsubscribe = subscribeAuthSession(() => { if (!current()) erase(); });
    return () => { alive.current = false; epoch.current++; command.current = null; unsubscribe(); };
  }, [namespace]);

  const invalidate = () => { command.current = null; setResult(null); setMessage(""); setChoice(""); };
  async function run(operation: () => Promise<void>, writing = false) {
    if (lock.current || !current()) return;
    lock.current = true; setBusy(true); setMessage("");
    const ticket = epoch.current;
    try { await operation(); }
    catch (error) {
      if (current() && ticket === epoch.current) {
        setResult(writing ? { state: "UNKNOWN", current: null, progress_domain_committed: null } : null);
        if (writing || error instanceof ProgressRequestError && [401, 403].includes(error.status)) {
          setTargets({ goals: [], dailies: [] }); setView(null);
        }
        const changed = error instanceof ProgressRequestError && error.status === 409 && error.code !== undefined;
        setMessage(changed ? "요청한 내용이나 승인 조건을 확인할 수 없습니다. 결과를 확인한 뒤 새로 검토해 주세요." :
          writing ? states.UNKNOWN : "대상·근거와 필수 선택을 확인해 주세요. 이전 승인을 자동 사용하지 않습니다.");
      }
    } finally { lock.current = false; if (current()) setBusy(false); }
  }
  function replace(next: CardResult) {
    if (!current()) return;
    // 가려진 응답/UNKNOWN을 이전 응답과 병합하지 않습니다.
    setResult(next);
    if (next.review_redacted || next.current?.status === "evaluation_blocked") {
      setTargets({ goals: [], dailies: [] }); setView(null); setGoal(""); setDaily("");
    }
  }
  const load = () => run(async () => { const next = await client.targets(); if (current()) { invalidate(); setTargets(next); } });
  const selectGoal = (id: string) => { if (lock.current || !current()) return;
    invalidate(); setGoal(id); setView(null); setDefinition(null); setRoot(""); setStateEffect("");
    void run(async () => { const next = await client.goal(id); if (current()) { setView(next.current); setDefinition(next.definition); } }); };
  const buckets = (view?.contributions ?? []).filter((r) => r.daily_life_event_id === daily);

  function draft(): CardDraft {
    const selected = buckets.find((b) => b.root_event_id === root);
    let effects: CardDraft["effects"];
    if (mode === "withdraw_unlink") {
      if (!selected) throw Error("link_required");
      return { request_id: randomUUID(), goal_id: goal, daily_id: daily, effects: [], unlink_link_id: selected.link_id, ...(choice ? { completion_choice: choice } : {}) };
    }
    if (mode === "set_state") effects = [{ kind: "set_state", reported_state_after: reported }];
    else if (mode === "review_definition") effects = [{ kind: "review_definition" }];
    else {
      if (mode !== "apply" && !selected) throw Error("root_required");
      effects = [{ kind: mode, daily_life_event_id: daily, performed_on: mode === "apply" ? day : selected!.performed_on,
        quantity_after: mode === "retract" ? "0.000" : mode === "reconfirm" ? selected!.quantity : amount,
        unit: definition?.unit ?? initial.unit, user_reported_performed: performed,
        ...(selected && mode !== "apply" ? { root_event_id: selected.root_event_id } : {}) }];
    }
    const needsDefinition = view?.status === "not_configured";
    if (stateEffect && (mode === "apply" || mode === "revise" && view?.reported_state !== "completed")) {
      effects.push({ kind: "set_state", reported_state_after: stateEffect });
    }
    if (needsDefinition) effects.unshift({ kind: "configure" });
    return { request_id: randomUUID(), goal_id: goal, daily_id: daily, effects,
      ...(needsDefinition ? { definition: initial } : {}), ...(choice ? { completion_choice: choice } : {}) };
  }
  const preview = () => run(async () => { const next = await client.preview(draft()); if (current()) { command.current = null; replace(next); } });
  const confirm = () => run(async () => {
    const review = result?.review;
    if (!review?.progress || result?.review_redacted) throw Error("review_required");
    command.current = { id: review.request_id, digest: review.card_digest };
    const ready = await client.prepare(review);
    if (!current()) return;
    if (!ready.confirmation_digest || ready.review_redacted || ready.review?.card_digest !== review.card_digest) throw Error("review_changed");
    const next = await client.confirm(review.request_id, review.card_digest, ready.confirmation_digest);
    replace(next);
  }, true);
  const check = () => run(async () => { if (command.current) replace(await client.get(command.current.id)); });
  const retry = () => run(async () => { const c = command.current; if (c) replace(await client.retry(c.id, c.digest)); }, true);
  const cancel = () => run(async () => { const c = command.current; if (c) replace(await client.cancel(c.id, c.digest)); else { setResult(null); } }, true);

  if (!current()) return null;
  const hidden = result?.review_redacted || result?.current?.status === "evaluation_blocked";
  const hideForm = hidden || result?.state === "UNKNOWN";
  const retryable = result && ["LINK_FAILED_PROGRESS_NOT_RUN", "LINK_COMMITTED_FINALIZE_FAILED", "LINKED_NOT_APPLIED", "APPLIED_FINALIZE_PENDING"].includes(result.state ?? "");
  const input = (label: string, value: string, change: (value: string) => void, numeric = false) => <View style={styles.field}>
    <Text style={styles.meta}>{label}</Text><TextInput accessibilityLabel={label} value={value} editable={!busy}
      onChangeText={(v) => { invalidate(); change(v); }} keyboardType={numeric ? "decimal-pad" : "default"} style={styles.input} />
  </View>;
  return <View style={styles.section}>
    <Text style={styles.title}>목표 수행 기록</Text>
    {!hideForm ? <>
      <Command label="대상 불러오기" disabled={busy} onPress={() => void load()} />
      <Choices label="목표" value={goal} options={targets.goals} choose={selectGoal} disabled={busy} />
      <Choices label="일상 기록" value={daily} options={targets.dailies} choose={(id) => { invalidate(); setDaily(id); setRoot(""); }} disabled={busy} />
      <Choices label="처리" value={mode} options={modes.map((id) => ({ id, label: effectNames[id] ?? "수행량 전체 철회 + 연결 해제" }))}
        choose={(id) => { invalidate(); setMode(id); setStateEffect(""); }} disabled={busy} />
      {mode !== "apply" && !["set_state", "review_definition"].includes(mode) ? <Choices label="기존 수행 기록" value={root}
        options={buckets.map((b) => ({ id: b.root_event_id, label: b.performed_on + " · " + b.quantity }))} choose={(id) => { invalidate(); setRoot(id); }} disabled={busy} /> : null}
      {["apply", "revise"].includes(mode) ? <>
        {input("반영 후 수행량", amount, setAmount, true)}
        {mode === "apply" ? input("수행 날짜 (YYYY-MM-DD)", day, setDay) : null}
        <TouchableOpacity accessibilityRole="checkbox" accessibilityLabel="직접 수행했다고 보고합니다" {...checkedProps(performed)} disabled={busy}
          onPress={() => { invalidate(); setPerformed(!performed); }} style={styles.option}><Text style={styles.text}>{performed ? "☑" : "☐"} 직접 수행했다고 보고합니다</Text></TouchableOpacity>
      </> : null}
      {view?.status === "not_configured" ? <>
        {input("목표량", initial.target_quantity, (v) => setInitial({ ...initial, target_quantity: v }), true)}
        <Choices label="단위" value={initial.unit} options={[{ id: "page", label: "쪽" }, { id: "count", label: "회" }, { id: "minute", label: "분" }]}
          choose={(v) => { invalidate(); setInitial({ ...initial, unit: v }); }} disabled={busy} />
        {input("기간 시작 (YYYY-MM-DD)", initial.period_start, (v) => setInitial({ ...initial, period_start: v }))}
        {input("기간 끝 (YYYY-MM-DD)", initial.period_end, (v) => setInitial({ ...initial, period_end: v }))}
        {input("시간대", initial.timezone, (v) => setInitial({ ...initial, timezone: v }))}
      </> : null}
      {mode === "set_state" ? <Choices label="자기 보고 상태" value={reported} options={["unreported", "in_progress", "completed"].map((id) => ({ id, label: stateName(id) }))}
        choose={(id) => { invalidate(); setReported(id); }} disabled={busy} /> : null}
      {mode === "apply" || mode === "revise" && view?.reported_state !== "completed" ? <Choices label="함께 반영할 자기 보고 상태" value={stateEffect}
        options={[{ id: "", label: "변경하지 않음" }, ...["unreported", "in_progress", "completed"].map((id) => ({ id, label: stateName(id) }))]}
        choose={(id) => { invalidate(); setStateEffect(id); }} disabled={busy} /> : null}
      {view?.reported_state === "completed" && ["revise", "retract", "withdraw_unlink"].includes(mode) ? <Choices label="하향 정정 후 상태 (필수)" value={choice}
        options={[{ id: "keep_completed", label: "완료 보고 유지" }, { id: "reopen_to_in_progress", label: "진행 중으로 재개" }]}
        choose={(id) => { command.current = null; setResult(null); setChoice(id); }} disabled={busy} /> : null}
      <Command label="반영 내용 검토" disabled={busy || !goal || !daily || !view} onPress={() => void preview()} />
    </> : null}
    {result ? <ProgressConfirmation result={result} /> : null}
    {result?.review?.progress && !hidden && (!result.state || result.state === "NOT_EXECUTED") ?
      <Command label="확인하고 반영" disabled={busy} onPress={() => void confirm()} /> : null}
    {command.current ? <Command label="결과 확인" disabled={busy} onPress={() => void check()} /> : null}
    {command.current && retryable && !hidden ? <Command label="명시적 재시도" disabled={busy} onPress={() => void retry()} /> : null}
    {result && !hidden && !["COMPLETED", "HISTORICAL_COMPLETION", "CANCELLED"].includes(result.state ?? "") ?
      <Command label="남은 실행 취소" disabled={busy} onPress={() => void cancel()} /> : null}
    {message ? <Text accessibilityRole="alert" style={styles.warning}>{message}</Text> : null}
  </View>;
}

const styles = StyleSheet.create({
  section: { paddingVertical: 18, borderTopWidth: 1, borderTopColor: "#383c43", gap: 8 },
  review: { borderWidth: 1, borderColor: "#4f6660", borderRadius: 8, padding: 14, gap: 8 },
  title: { color: "#eef0f3", fontSize: 17, fontWeight: "600", flexShrink: 1 },
  text: { color: "#d2d7de", fontSize: 14, lineHeight: 21, flexShrink: 1 },
  meta: { color: "#a5adb8", fontSize: 12, lineHeight: 18, flexShrink: 1 },
  warning: { color: "#e7ca83", fontSize: 14, lineHeight: 21, flexShrink: 1 },
  field: { gap: 4 }, option: { minHeight: 44, justifyContent: "center", paddingVertical: 8 },
  command: { minHeight: 44, justifyContent: "center", paddingVertical: 10 }, commandText: { color: "#a3dbc8", fontSize: 14, flexShrink: 1 },
  disabled: { opacity: 0.45 }, input: { minHeight: 44, borderWidth: 1, borderColor: "#555b65", borderRadius: 4, color: "#eef0f3", padding: 10, fontSize: 14 },
});
