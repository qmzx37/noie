import React, { useEffect, useMemo, useRef, useState } from "react";
import { Platform, StyleSheet, Text, TextInput, TouchableOpacity, View } from "react-native";
import { getAuthSessionGeneration, subscribeAuthSession } from "../../auth/authSession";
import { createPlaceReviewClient, replacementFromInput, PlaceCandidate, PlaceContext, PlaceOperation,
  PlaceReviewInput, PlaceSource } from "../../noie/placeReviewApi";

const operations: { id: PlaceOperation; label: string }[] = [
  { id: "link", label: "장소 선택" }, { id: "create_identity", label: "새 장소명으로 연결" },
  { id: "add_alias", label: "별칭 추가" }, { id: "set_primary", label: "대표명 변경" },
  { id: "correct_report", label: "기록 내용 정정" }, { id: "change_preference", label: "이전 선호 정정" },
  { id: "withdraw", label: "이 기억 철회" },
];
const stateLabels: Record<string, string> = { pending_confirmation: "승인 대기", ready: "승인됨 · 아직 적용 전",
  failed: "처리 결과 확인 필요", completed: "장소 기억 변경을 적용했어요.", rejected: "승인하지 않았어요.",
  unavailable: "현재 근거를 확인할 수 없어 변경 내용을 가렸어요.", expired: "승인 기한이 지났어요. 새 요청이 필요해요." };

function Command({ label, run, disabled = false }: { label: string; run: () => void; disabled?: boolean }) {
  return <TouchableOpacity accessibilityRole="button" accessibilityLabel={label} disabled={disabled} onPress={run}
    style={[styles.command, disabled && styles.disabled]}><Text style={styles.commandText}>{label}</Text></TouchableOpacity>;
}

function Choices({ label, value, rows, choose, disabled }: { label: string; value: string;
  rows: { id: string; label: string }[]; choose: (value: string) => void; disabled: boolean }) {
  const [open, setOpen] = useState(false);
  return <View style={styles.field}>
    <Command label={label + ": " + (rows.find(r => r.id === value)?.label ?? "선택")} disabled={disabled} run={() => setOpen(!open)} />
    {open ? rows.map(row => <TouchableOpacity key={row.id} accessibilityRole="radio"
      accessibilityState={{ checked: value === row.id }} {...(Platform.OS === "web" ? { accessibilityChecked: value === row.id } : {})}
      disabled={disabled} onPress={() => { choose(row.id); setOpen(false); }} style={styles.option}>
      <Text style={styles.text}>{value === row.id ? "● " : "○ "}{row.label}</Text>
    </TouchableOpacity>) : null}
  </View>;
}

export function PlaceMemoryCard({ source, available, disabled, onPrepare }: { source: PlaceSource; available?: boolean; disabled: boolean;
  onPrepare: (text: string, input: PlaceReviewInput) => Promise<void> }) {
  const [generation, setGeneration] = useState(getAuthSessionGeneration());
  const client = useMemo(() => createPlaceReviewClient(generation), [generation]);
  const epoch = useRef(0); const alive = useRef(true); const lock = useRef<object | null>(null);
  const [context, setContext] = useState<PlaceContext | null>(null); const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false); const [reportId, setReportId] = useState("");
  const [operation, setOperation] = useState<PlaceOperation>("link");
  const [candidates, setCandidates] = useState<PlaceCandidate[]>([]); const [identityId, setIdentityId] = useState("");
  const [query, setQuery] = useState(""); const [alias, setAlias] = useState(""); const [aliasId, setAliasId] = useState("");
  const [statement, setStatement] = useState(""); const [target, setTarget] = useState(""); const [purpose, setPurpose] = useState("");
  const [preference, setPreference] = useState<"like" | "dislike">("like");
  const current = () => alive.current && getAuthSessionGeneration() === generation;
  const erase = () => { epoch.current++; lock.current = null; setBusy(false); setContext(null); setCandidates([]);
    setIdentityId(""); setReportId(""); setNotice(""); setAlias(""); setStatement(""); setTarget(""); setPurpose(""); setQuery(""); };
  useEffect(() => {
    alive.current = true;
    const unsubscribe = subscribeAuthSession(() => { erase(); setGeneration(getAuthSessionGeneration()); });
    return () => { alive.current = false; epoch.current++; unsubscribe(); };
  }, [source.conversationId, source.messageId]);
  async function run<T>(operation: () => Promise<T>, apply: (value: T) => void) {
    if (lock.current || !current()) return;
    const ticket = epoch.current; const token = {}; lock.current = token; setBusy(true); setNotice("");
    try { const value = await operation(); if (current() && ticket === epoch.current) apply(value); }
    catch (error) { if (current() && ticket === epoch.current) setNotice(error instanceof Error ? error.message : "현재 상태를 확인하지 못했어요."); }
    finally { if (lock.current === token) lock.current = null; if (current() && ticket === epoch.current) setBusy(false); }
  }
  const reload = () => run(() => client.context(source), setContext);
  useEffect(() => { erase(); void reload(); }, [source.conversationId, source.messageId, generation]);
  const report = context?.reports.find(r => r.id === reportId);
  const blocked = disabled || busy;
  const changeOperation = (value: string) => { setOperation(value as PlaceOperation); setIdentityId(""); setCandidates([]); setAliasId(""); setNotice(""); };
  async function prepare() {
    if (!report) throw new Error("변경할 기록을 다시 선택해 주세요.");
    const input: PlaceReviewInput = { version: "place-review-v1", origin_message_id: source.messageId,
      place_event_id: report.id, expected_event_digest: report.record_digest, operation };
    let text = "이 장소 기억을 철회해줘.";
    if (operation === "link") {
      const chosen = candidates.find(c => c.identity_id === identityId); if (!chosen) throw new Error("연결할 장소를 다시 선택해 주세요.");
      input.identity_id = chosen.identity_id; input.expected_target_digest = chosen.target_digest;
      text = `선택한 장소 ${chosen.label}에 이 장소 기록만 연결해줘.`;
    } else if (operation === "create_identity") {
      input.alias = alias.trim(); text = `${input.alias}라는 새 장소명으로 이 기록을 연결해줘.`;
    } else if (operation === "add_alias" || operation === "set_primary") {
      if (!report.identity) throw new Error("연결된 장소를 다시 확인해 주세요.");
      input.identity_id = report.identity.id; input.expected_target_digest = report.identity.target_digest;
      if (operation === "add_alias") { input.alias = alias.trim(); text = `${input.alias}라는 별칭을 이 장소에 추가해줘.`; }
      else {
        const chosen = report.identity.aliases.find(a => a.id === aliasId); if (!chosen) throw new Error("대표 명칭을 다시 선택해 주세요.");
        input.alias_id = chosen.id; text = `${chosen.label}을 이 장소의 대표명으로 변경해줘.`;
      }
    } else if (operation === "correct_report" || operation === "change_preference") {
      input.replacement = replacementFromInput(report, statement, target, purpose, preference); text = statement;
    }
    await onPrepare(text, input);
  }
  if (!current() || !context?.reports.length && !context?.actions.length && !available && !notice) return null;
  return <View testID="place-memory-card" style={styles.card}>
    <Text style={styles.title}>장소 기억</Text>
    {notice ? <Text accessibilityRole="alert" style={styles.notice}>{notice}</Text> : null}
    <Command label="장소 상태 확인" disabled={blocked} run={() => void reload()} />
    {context?.reports.length ? <>
      <Choices label="변경할 기록" value={reportId} rows={context.reports.map(r => ({ id: r.id,
        label: `${r.place_name || "철회된 기록"} · ${r.kind === "preference" ? "선호" : r.kind === "visit" ? "방문" : "현재 장소"} · ${r.id.slice(-6)}` }))}
        disabled={blocked} choose={id => { setReportId(id); setOperation("link"); setCandidates([]); setIdentityId("");
          setAliasId(""); setAlias(""); setStatement(""); setTarget(""); setPurpose(""); setQuery(""); setNotice(""); }} />
      {report ? <>
        <Text style={styles.text}>사용자 원문: {report.original_text}</Text>
        <Text style={styles.text}>조회한 보고: {report.current_text}</Text>
        <Text style={styles.text}>조회한 연결: {report.identity?.label ?? "미연결"}</Text>
        {report.state === "withdrawn" ? <Text style={styles.notice}>철회된 장소 기억이에요.</Text> : <>
          <Choices label="변경 내용" value={operation} rows={operations.filter(o =>
            !["add_alias", "set_primary"].includes(o.id) || report.identity).filter(o => o.id !== "change_preference" || report.kind === "preference")}
            disabled={blocked} choose={changeOperation} />
          {operation === "link" ? <>
            <TextInput accessibilityLabel="장소 검색어" placeholder="사용자가 지정한 장소명" placeholderTextColor="#a2aab5"
              style={styles.input} value={query} onChangeText={value => { setQuery(value); setCandidates([]); setIdentityId(""); }} maxLength={100} editable={!blocked} />
            <Command label="장소 후보 조회" disabled={blocked || !query.trim()} run={() => void run(
              () => client.candidates(source, report, query.trim()), rows => { setCandidates(rows); setIdentityId(""); if (!rows.length) setNotice("확인된 장소 후보가 없어요."); })} />
            {candidates.length ? <Choices label="연결할 장소" value={identityId} rows={candidates.map((c, i) => ({ id: c.identity_id,
              label: `${i + 1}. ${c.label} · 최초 명칭 ${c.source_label} · ${c.identity_id.slice(-6)}` }))} choose={setIdentityId} disabled={blocked} /> : null}
          </> : null}
          {operation === "create_identity" || operation === "add_alias" ? <TextInput accessibilityLabel="새 장소 명칭"
            placeholder="사용자가 지정할 이름" placeholderTextColor="#a2aab5" style={styles.input} value={alias} onChangeText={setAlias} maxLength={120} editable={!blocked} /> : null}
          {operation === "set_primary" && report.identity ? <Choices label="대표 명칭" value={aliasId}
            rows={report.identity.aliases.map(a => ({ id: a.id, label: a.label }))} choose={setAliasId} disabled={blocked} /> : null}
          {operation === "correct_report" || operation === "change_preference" ? <>
            <TextInput accessibilityLabel="정정 보고 원문" placeholder="정확한 본인의 장소 보고" placeholderTextColor="#a2aab5" multiline
              style={styles.input} value={statement} onChangeText={setStatement} maxLength={120} editable={!blocked} />
            <TextInput accessibilityLabel="정정 장소 표현" placeholder="보고 원문에 있는 장소 표현" placeholderTextColor="#a2aab5"
              style={styles.input} value={target} onChangeText={setTarget} maxLength={120} editable={!blocked} />
            <TextInput accessibilityLabel="정정 목적 표현" placeholder="보고 원문에 있는 목적 (선택)" placeholderTextColor="#a2aab5"
              style={styles.input} value={purpose} onChangeText={setPurpose} maxLength={40} editable={!blocked} />
            {report.kind === "preference" ? <Choices label="보고한 선호" value={preference} rows={[{ id: "like", label: "좋아함" },
              { id: "dislike", label: "좋아하지 않음" }]} choose={v => setPreference(v as "like" | "dislike")} disabled={blocked} /> : null}
          </> : null}
          <Command label="변경 내용 검토" disabled={blocked || operation === "link" && !identityId ||
            ["add_alias", "set_primary"].includes(operation) && !report.identity ||
            ["create_identity", "add_alias"].includes(operation) && !alias.trim() || operation === "set_primary" && !aliasId ||
            ["correct_report", "change_preference"].includes(operation) && (!statement.trim() || !target.trim())}
            run={() => void run(prepare, () => setNotice("변경 요청을 보냈어요. 승인 결과는 별도로 확인해 주세요."))} />
        </>}
      </> : null}
    </> : null}
    {context?.actions.map(review => <View key={review.action_id} testID="place-review" style={styles.review}>
      <Text style={styles.title}>{stateLabels[review.state] ?? "현재 상태를 확인해 주세요."}</Text>
      {review.state === "completed" && review.after ? <>
        <Text style={styles.text}>이 요청의 처리: {operations.find(o => o.id === review.after?.operation)?.label}
          {review.after.label ? ` → ${review.after.label}` : ""}</Text>
        <Text style={styles.meta}>과거 요청의 처리 결과이며 현재 상태와는 구분해 주세요.</Text>
      </> : null}
      {review.before && review.after ? <>
        <Text style={styles.text}>대상 기록: {review.before.current_text}</Text>
        <Text style={styles.text}>기존 장소: {review.before.identity?.label ?? review.before.place_name}</Text>
        <Text style={styles.text}>변경: {operations.find(o => o.id === review.after?.operation)?.label}
          {review.after.label ? ` → ${review.after.label}` : ""}</Text>
        {review.after.report ? <Text style={styles.text}>정정 보고: {review.request_text}</Text> : null}
        <Text style={styles.meta}>{review.scope}</Text>
      </> : null}
      {["pending_confirmation", "ready", "failed"].includes(review.state) ? <View style={styles.actions}>
        <Command label={review.state === "pending_confirmation" ? "장소 변경 승인" : "장소 변경 수동 재시도"} disabled={blocked}
          run={() => void run(async () => { await client.approve(review); return client.context(source); }, setContext)} />
        {review.state === "pending_confirmation" ? <Command label="장소 변경 거절" disabled={blocked}
          run={() => void run(async () => { await client.decline(review); return client.context(source); }, setContext)} /> : null}
      </View> : null}
    </View>)}
  </View>;
}

const styles = StyleSheet.create({
  card: { marginTop: 12, borderTopWidth: 1, borderColor: "#465247", paddingTop: 10, minWidth: 0, width: "100%" },
  title: { color: "#f1f4f2", fontSize: 14, fontWeight: "600", marginBottom: 6 },
  text: { color: "#e0e7e2", fontSize: 13, lineHeight: 20, flexShrink: 1 },
  meta: { color: "#abbcaf", fontSize: 12, lineHeight: 18, marginTop: 6 },
  notice: { color: "#f4d595", fontSize: 13, lineHeight: 20 },
  command: { paddingHorizontal: 10, paddingVertical: 9, borderWidth: 1, borderColor: "#5a7462", borderRadius: 6, alignSelf: "flex-start", maxWidth: "100%" },
  commandText: { color: "#d9f3df", fontSize: 13, flexShrink: 1 },
  disabled: { opacity: 0.45 }, field: { marginVertical: 6 }, option: { paddingVertical: 8 },
  input: { minHeight: 40, padding: 8, marginVertical: 5, borderWidth: 1, borderColor: "#68736d", borderRadius: 4, color: "#f2f6f3", fontSize: 13 },
  review: { marginTop: 12, borderTopWidth: 1, borderColor: "#495950", paddingTop: 10 },
  actions: { flexDirection: "row", flexWrap: "wrap", gap: 8, marginTop: 8 },
});
