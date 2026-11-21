import React, { useEffect, useRef, useState } from "react";
import { AppState, StyleSheet, Switch, Text, TextInput, TouchableOpacity, View } from "react-native";
import { getAuthSessionGeneration, subscribeAuthSession } from "../../auth/authSession";
import { createDailyRevisionClient, DailyRecord, DailyRevisionRequestError, DailyRevisionReview } from "../../noie/dailyRevisionApi";
import { getLocalDateString } from "../../noie/dateUtils";

function Command({ label, onPress, disabled = false }: { label: string; onPress: () => void; disabled?: boolean }) {
  return <TouchableOpacity accessibilityRole="button" accessibilityLabel={label} onPress={onPress} disabled={disabled}
    style={[styles.command, disabled && styles.disabled]}><Text style={styles.commandText}>{label}</Text></TouchableOpacity>;
}

// Mounted only inside the existing Daily screen; server records are memory-only.
export function DailyRevisionRecords({ selectedDate }: { selectedDate: string }) {
  const generation = useRef(getAuthSessionGeneration()).current;
  const client = useRef(createDailyRevisionClient(generation));
  const live = useRef(true), serial = useRef(0), running = useRef(false);
  const date = useRef(selectedDate);
  const appState = useRef(AppState.currentState);
  const [rows, setRows] = useState<DailyRecord[]>([]);
  const [selected, setSelected] = useState<DailyRecord | null>(null);
  const [summary, setSummary] = useState("");
  const [review, setReview] = useState<DailyRevisionReview | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [sourceRequired, setSourceRequired] = useState(false);
  const [sourceConfirmed, setSourceConfirmed] = useState(false);
  const [edited, setEdited] = useState(false);
  const accountActive = () => generation === getAuthSessionGeneration();
  const reset = () => { setRows([]); setSelected(null); setSummary(""); setReview(null); setSourceRequired(false); setSourceConfirmed(false); setEdited(false); };
  const available = () => live.current && accountActive() && appState.current === "active";
  const interactive = () => available() && date.current === selectedDate;
  const valid = (ticket: number) => available() && serial.current === ticket;
  async function reload(message = "") {
    if (running.current || !available()) return;
    running.current = true; setBusy(true); reset(); setNotice(message);
    const ticket = ++serial.current;
    try { const result = await client.current.list(); if (valid(ticket)) setRows(result); }
    catch { if (valid(ticket)) { reset(); setNotice("최신 기록을 불러오지 못했어요."); } }
    finally { if (valid(ticket)) { running.current = false; setBusy(false); } }
  }
  useEffect(() => {
    live.current = true;
    if (!client.current.active()) client.current = createDailyRevisionClient(generation);
    running.current = false;
    reload();
    const unsubscribe = subscribeAuthSession(() => {
      if (!accountActive()) { ++serial.current; client.current.dispose(); reset(); setNotice(""); running.current = false; setBusy(false); }
    });
    const subscription = AppState.addEventListener("change", state => {
      if (state === appState.current) return;
      appState.current = state;
      ++serial.current; client.current.dispose(); reset(); setNotice(""); running.current = false; setBusy(false);
      if (state === "active" && accountActive()) { client.current = createDailyRevisionClient(generation); reload(); }
    });
    return () => { live.current = false; ++serial.current; client.current.dispose(); unsubscribe(); subscription.remove(); };
  }, []);
  useEffect(() => {
    if (date.current === selectedDate) return;
    date.current = selectedDate;
    ++serial.current; client.current.dispose(); client.current = createDailyRevisionClient(generation);
    running.current = false; setBusy(false); reset(); setNotice(""); reload();
  }, [selectedDate]);

  async function choose(row: DailyRecord) {
    if (running.current || !interactive()) return;
    running.current = true; setBusy(true); reset(); setNotice("");
    const ticket = ++serial.current;
    try { const current = await client.current.get(row.id); if (valid(ticket)) { setSelected(current); setSummary(current.summary); } }
    catch { if (valid(ticket)) { reset(); setNotice("기록에 접근할 수 없어요. 다시 불러와 주세요."); } }
    finally { if (valid(ticket)) { running.current = false; setBusy(false); } }
  }
  async function prepare(operation: "correct" | "withdraw") {
    if (running.current || !selected || !interactive()) return;
    if (operation === "correct" && sourceRequired && (!edited || !sourceConfirmed)) return;
    running.current = true; setBusy(true); setNotice("");
    const ticket = ++serial.current;
    try { const value = await client.current.prepare(selected, operation, summary, undefined,
      operation === "correct" && sourceRequired ? summary : undefined); if (valid(ticket)) setReview(value); }
    catch (error) { if (valid(ticket)) {
      if (error instanceof DailyRevisionRequestError && error.sourceRequired) {
        setSourceRequired(true); setSourceConfirmed(false); setNotice("새 정정 내용을 직접 입력하고 확인해 주세요.");
      } else { reset(); setNotice("기록 상태가 달라졌거나 접근할 수 없어요. 내용을 다시 확인해 주세요."); }
    } }
    finally { if (valid(ticket)) { running.current = false; setBusy(false); } }
  }
  async function confirm() {
    if (running.current || !review || !interactive()) return;
    running.current = true; setBusy(true); setNotice("");
    const ticket = ++serial.current;
    let message = "처리 결과가 불확실해요. 다시 요청하기 전에 최신 기록을 확인해 주세요.";
    try {
      const result = await client.current.confirm(review);
      if (result === "COMPLETED") message = "변경 요청을 처리했어요.";
      if (result === "HISTORICAL") message = "이미 처리된 요청이에요. 현재 기록을 다시 불러왔어요.";
    } catch { /* An unknown write outcome is not a failed-domain or success claim. */ }
    finally {
      if (valid(ticket)) { running.current = false; setBusy(false); reset(); await reload(message); }
    }
  }
  async function decline() {
    if (running.current || !review || !interactive()) return;
    running.current = true; setBusy(true);
    const ticket = ++serial.current;
    let message = "거절 상태를 확인하지 못했어요. 현재 기록을 다시 확인해 주세요.";
    try { await client.current.decline(review); message = "변경 요청을 거절했어요."; }
    catch { /* Refusal transport failure must not claim a completed server rejection. */ }
    finally { if (valid(ticket)) { running.current = false; setBusy(false); reset(); await reload(message); } }
  }
  if (!interactive()) return null;
  const visible = rows.filter(row => getLocalDateString(new Date(row.created_at)) === selectedDate);
  return <View style={styles.section}>
    <View style={styles.header}><Text style={styles.title}>저장된 기록</Text>
      <Command label="기록 다시 불러오기" disabled={busy} onPress={() => { reload(); }} /></View>
    {notice ? <Text accessibilityRole="alert" style={styles.notice}>{notice}</Text> : null}
    {busy ? <Text style={styles.meta}>확인 중…</Text> : null}
    {!busy && !selected && visible.length === 0 && !notice ? <Text style={styles.meta}>이 날짜에 불러온 기록이 없어요.</Text> : null}
    {!selected ? visible.map(row => <TouchableOpacity key={row.id} accessibilityRole="button" accessibilityLabel="저장 기록 선택"
      disabled={busy} onPress={() => { choose(row); }} style={styles.row}>
      <Text style={styles.text}>{row.summary}</Text><Text style={styles.meta}>{row.category ?? "기록"}</Text>
    </TouchableOpacity>) : null}
    {selected && !review ? <View>
      <Text style={styles.text}>{selected.summary}</Text>
      <TextInput accessibilityLabel="정정할 기록 내용" value={summary} onChangeText={value => {
        setSummary(value); setEdited(true); setSourceConfirmed(false); setReview(null);
      }} editable={!busy}
        maxLength={200} multiline style={styles.input} />
      {sourceRequired ? <View style={styles.header}>
        <Text style={styles.text}>직접 입력한 내용을 정정 원문으로 확인</Text>
        <Switch accessibilityLabel="새 정정 원문 확인" value={sourceConfirmed} disabled={busy || !edited}
          onValueChange={setSourceConfirmed} />
      </View> : null}
      <View style={styles.actions}>
        <Command label="정정 내용 확인" disabled={busy || !summary.trim() || sourceRequired && (!edited || !sourceConfirmed)} onPress={() => { prepare("correct"); }} />
        <Command label="기록 철회 확인" disabled={busy} onPress={() => { prepare("withdraw"); }} />
        <Command label="기록 닫기" disabled={busy} onPress={() => { reload(); }} />
      </View>
    </View> : null}
    {review ? <View>
      <Text style={styles.title}>{review.daily_revision_review.operation === "withdraw" ? "이 기록을 철회할까요?" : "이 내용으로 정정할까요?"}</Text>
      {review.daily_revision_review.operation === "correct" ? <Text style={styles.text}>{review.daily_revision_review.summary}</Text> : null}
      <View style={styles.actions}>
        <Command label="변경 승인" disabled={busy} onPress={() => { confirm(); }} />
        <Command label="승인 안 함" disabled={busy} onPress={() => { decline(); }} />
      </View>
    </View> : null}
  </View>;
}

const styles = StyleSheet.create({
  section: { marginTop: 16, paddingVertical: 12, borderTopWidth: 1, borderColor: "#e5e7eb" },
  header: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap" },
  title: { fontSize: 16, fontWeight: "600", color: "#111827", flexShrink: 1 },
  text: { fontSize: 14, color: "#374151", flexShrink: 1 },
  meta: { fontSize: 12, color: "#6b7280", marginVertical: 6 },
  notice: { fontSize: 13, color: "#9f1239", marginVertical: 8 },
  row: { paddingVertical: 10, borderBottomWidth: 1, borderColor: "#e5e7eb" },
  actions: { flexDirection: "row", flexWrap: "wrap", marginTop: 8 },
  command: { paddingVertical: 10, paddingRight: 16, minHeight: 44 },
  commandText: { fontSize: 13, color: "#0369a1" },
  disabled: { opacity: 0.45 },
  input: { borderWidth: 1, borderColor: "#9ca3af", borderRadius: 4, padding: 10, minHeight: 76, marginTop: 10, color: "#111827" },
});
