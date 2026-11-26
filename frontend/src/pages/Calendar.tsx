import { FormEvent, useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { api, todayStr } from "../api";
import { fmtTime } from "../components/TodayPanel";
import { ErrorNote, Modal, PageHead, Skeleton, Toast } from "../components/ui";
import { useApi, useToast } from "../hooks";

// 통합 캘린더: Google 일정(읽기 전용) + Pensieve 의 내 일정·할 일 마감·마일스톤·노트 작성일.
// 날짜는 모두 서버(앱 시간대)가 준 YYYY-MM-DD 문자열로 다룬다. 브라우저 시간대로 바꾸지 않는다.

type Kind = "google" | "event" | "todo" | "milestone" | "note";
const LAYERS: { kind: Kind; label: string; desc: string }[] = [
  { kind: "google", label: "Google 캘린더", desc: "읽기 전용" },
  { kind: "event", label: "내 일정", desc: "Pensieve에 저장" },
  { kind: "todo", label: "할 일 마감", desc: "마감일이 있는 할 일" },
  { kind: "milestone", label: "마일스톤", desc: "프로젝트 마일스톤" },
  { kind: "note", label: "연구 노트", desc: "노트 작성일" },
];
const KIND_LABEL: Record<Kind, string> = { google: "Google", event: "내 일정", todo: "할 일", milestone: "마일스톤", note: "노트" };
const WEEK = ["일", "월", "화", "수", "목", "금", "토"];
const LAYER_KEY = "pensieve.calendar.layers";
const DEFAULT_ON: Kind[] = ["google", "event", "todo", "milestone"];

// ---- 날짜 문자열 계산(UTC 기준으로만 더하고 빼므로 시간대 영향 없음) ----
const toUTC = (s: string) => { const [y, m, d] = s.split("-").map(Number); return Date.UTC(y, m - 1, d); };
const fromUTC = (ms: number) => new Date(ms).toISOString().slice(0, 10);
const addDays = (s: string, n: number) => fromUTC(toUTC(s) + n * 86400000);
const weekday = (s: string) => new Date(toUTC(s)).getUTCDay();
const monthStart = (s: string) => s.slice(0, 8) + "01";
const addMonths = (s: string, n: number) => {
  const [y, m] = s.split("-").map(Number);
  const d = new Date(Date.UTC(y, m - 1 + n, 1));
  return d.toISOString().slice(0, 10);
};

/** 항목이 걸쳐 있는 날짜들(화면 범위 안에서). 종일 일정의 end 는 배타적, 시간 일정은 끝 시각이 속한 날까지. */
function daysOf(it: any, from: string, to: string): string[] {
  const s = it.start.slice(0, 10);
  let last = s;
  if (it.end) {
    const e = it.end.slice(0, 10);
    if (it.all_day) last = addDays(e, -1);
    else last = /T00:00(:00)?/.test(it.end) && e > s ? addDays(e, -1) : e;
  }
  if (last < s) last = s;
  const out: string[] = [];
  for (let d = s < from ? from : s; d <= last && d < to; d = addDays(d, 1)) out.push(d);
  return out;
}

function timeLabel(it: any, day: string, t: (k: string) => string) {
  if (it.all_day) return t("종일");
  const s = it.start.slice(0, 10);
  if (day !== s) return t("계속");
  return fmtTime(it.start) + (it.end && it.end.slice(0, 10) === s ? "–" + fmtTime(it.end) : "");
}

function loadLayers(): Kind[] {
  try { const v = JSON.parse(localStorage.getItem(LAYER_KEY) || "null"); if (Array.isArray(v)) return v; } catch { /* 무시 */ }
  return DEFAULT_ON;
}

type Form = { id?: number; title: string; all_day: boolean; sdate: string; stime: string; edate: string; etime: string; location: string; project_id: string; memo: string };

export default function Calendar() {
  const { t } = useTranslation();
  const today = todayStr();
  const [month, setMonth] = useState(monthStart(today));
  const [selected, setSelected] = useState(today);
  const [layers, setLayers] = useState<Kind[]>(loadLayers);
  const [form, setForm] = useState<Form | null>(null);
  const [saving, setSaving] = useState(false);
  const toast = useToast();
  useEffect(() => { try { localStorage.setItem(LAYER_KEY, JSON.stringify(layers)); } catch { /* 무시 */ } }, [layers]);

  // 6주 격자(일요일 시작)
  const gridStart = addDays(month, -weekday(month));
  const gridEnd = addDays(gridStart, 42);
  const cal = useApi<any>(`/calendar/range?start=${gridStart}&end=${gridEnd}`);
  const projects = useApi<any[]>("/projects");

  const byDay = useMemo(() => {
    const m: Record<string, any[]> = {};
    (cal.data?.items || []).filter((it: any) => layers.includes(it.kind)).forEach((it: any) => {
      daysOf(it, gridStart, gridEnd).forEach((d) => (m[d] ||= []).push(it));
    });
    return m;
  }, [cal.data, layers, gridStart, gridEnd]);
  const counts = useMemo(() => {
    const c: Record<string, number> = {};
    (cal.data?.items || []).forEach((it: any) => { if (daysOf(it, month, addMonths(month, 1)).length) c[it.kind] = (c[it.kind] || 0) + 1; });
    return c;
  }, [cal.data, month]);

  const go = (n: number) => { const m = addMonths(month, n); setMonth(m); setSelected(m); };
  const goToday = () => { setMonth(monthStart(today)); setSelected(today); };
  const pick = (d: string) => { setSelected(d); if (d.slice(0, 7) !== month.slice(0, 7)) setMonth(monthStart(d)); };
  const toggle = (k: Kind) => setLayers((ls) => (ls.includes(k) ? ls.filter((x) => x !== k) : [...ls, k]));
  const [y, mo] = month.split("-").map(Number);

  const openNew = (d: string) => setForm({ title: "", all_day: false, sdate: d, stime: "10:00", edate: d, etime: "11:00", location: "", project_id: "", memo: "" });
  const openEdit = (it: any) => setForm({
    id: it.event_id, title: it.title, all_day: it.all_day, sdate: it.start.slice(0, 10), stime: it.all_day ? "10:00" : fmtTime(it.start),
    edate: it.end ? (it.all_day ? addDays(it.end.slice(0, 10), -1) : it.end.slice(0, 10)) : it.start.slice(0, 10),
    etime: it.end && !it.all_day ? fmtTime(it.end) : "", location: it.location || "", project_id: it.project_id ? String(it.project_id) : "", memo: it.memo || "",
  });
  const save = async (e: FormEvent) => {
    e.preventDefault();
    if (!form || !form.title.trim()) return;
    const body = {
      title: form.title.trim(), all_day: form.all_day, location: form.location, memo: form.memo,
      project_id: form.project_id ? Number(form.project_id) : null,
      start: form.all_day ? `${form.sdate}T00:00` : `${form.sdate}T${form.stime || "00:00"}`,
      end: form.all_day ? `${form.edate || form.sdate}T00:00` : form.etime ? `${form.edate || form.sdate}T${form.etime}` : null,
    };
    setSaving(true);
    try {
      if (form.id) await api.put(`/calendar/events/${form.id}`, body); else await api.post("/calendar/events", body);
      if (!layers.includes("event")) setLayers([...layers, "event"]);
      setForm(null); setSelected(form.sdate); if (form.sdate.slice(0, 7) !== month.slice(0, 7)) setMonth(monthStart(form.sdate));
      toast.show(t(form.id ? "일정을 수정했습니다." : "내 일정을 추가했습니다.")); cal.reload(true);
    } catch (err: any) { toast.show(err.message); } finally { setSaving(false); }
  };
  const remove = async (it: any) => {
    if (!window.confirm(t("이 일정을 삭제할까요? (Pensieve의 내 일정만 삭제되며 Google 캘린더에는 영향이 없습니다)"))) return;
    await api.del(`/calendar/events/${it.event_id}`); toast.show(t("일정을 삭제했습니다.")); cal.reload(true);
  };

  const g = cal.data?.google;
  const dayItems = byDay[selected] || [];
  const cells = Array.from({ length: 42 }, (_, i) => addDays(gridStart, i));

  return (
    <>
      <PageHead title={t("캘린더")} desc={t("Google 캘린더 일정(읽기 전용)과 Pensieve에서 작성한 내 일정·할 일 마감·마일스톤을 한 달력에서 봅니다.")}>
        <button className="btn primary" onClick={() => openNew(selected)}>+ {t("내 일정 추가")}</button>
      </PageHead>

      <div className="cal-layers" role="group" aria-label={t("표시할 항목")}>
        {LAYERS.map((l) => (
          <button key={l.kind} type="button" className={"cal-layer" + (layers.includes(l.kind) ? " on" : "")} aria-pressed={layers.includes(l.kind)}
            onClick={() => toggle(l.kind)} title={t(l.desc)}>
            <span className={`cal-swatch k-${l.kind}`} aria-hidden="true" />{t(l.label)}
            <span className="muted small">{counts[l.kind] ? counts[l.kind] : ""}</span>
          </button>
        ))}
      </div>

      {g && !g.connected && (
        <div className="notice" style={{ marginBottom: 12 }}>{t("Google 캘린더가 연결되지 않아 Pensieve 항목만 보입니다.")} <Link to="/settings">{t("설정 → 캘린더 연동")}</Link>{t("에서 iCal 비공개 주소를 넣으면 Google 일정도 함께 보입니다.")}</div>
      )}
      {g?.reauth_required && <div className="notice warn" style={{ marginBottom: 12 }}>{t("Google 연결이 만료되었습니다.")} <Link to="/settings">{t("다시 연결")}</Link></div>}
      {g?.error && <div className="notice danger" style={{ marginBottom: 12 }}>{t("Google 일정을 읽지 못했습니다")}: {g.error}</div>}
      {!g?.error && g?.errors?.length > 0 && <p className="small muted">※ {t("일부 캘린더를 읽지 못했습니다")}: {g.errors.map((e: any) => e.label).join(", ")} — <Link to="/settings">{t("설정에서 확인")}</Link></p>}

      <div className="cal-layout">
        <section className="card cal-month" aria-label={t("월간 달력")}>
          <div className="panel-title">
            <h2 aria-live="polite">{t("{{y}}년 {{m}}월", { y, m: mo })}</h2>
            <div className="row">
              <button className="btn sm" onClick={() => go(-1)} aria-label={t("이전 달")}>‹</button>
              <button className="btn sm" onClick={goToday}>{t("오늘")}</button>
              <button className="btn sm" onClick={() => go(1)} aria-label={t("다음 달")}>›</button>
            </div>
          </div>
          {cal.error ? <ErrorNote message={cal.error} onRetry={cal.reload} /> : (
            <div className={"cal-grid" + (cal.loading ? " loading" : "")} role="grid" aria-label={t("{{y}}년 {{m}}월", { y, m: mo })}>
              {WEEK.map((w, i) => <div key={w} role="columnheader" className={"cal-wd" + (i === 0 ? " sun" : i === 6 ? " sat" : "")}>{t(w)}</div>)}
              {cells.map((d) => {
                const its = byDay[d] || [];
                const out = d.slice(0, 7) !== month.slice(0, 7);
                const wd = weekday(d);
                return (
                  <button key={d} type="button" role="gridcell" aria-selected={d === selected}
                    className={"cal-cell" + (out ? " out" : "") + (d === today ? " today" : "") + (d === selected ? " sel" : "") + (wd === 0 ? " sun" : wd === 6 ? " sat" : "")}
                    onClick={() => pick(d)} onDoubleClick={() => openNew(d)}
                    aria-label={`${d}${d === today ? " " + t("오늘") : ""}, ${t("{{n}}건", { n: its.length })}`}>
                    <span className="cal-day">{Number(d.slice(8))}</span>
                    <span className="cal-items">
                      {its.slice(0, 3).map((it) => (
                        <span key={it.id} className={`cal-chip k-${it.kind}` + (it.done ? " done" : "")}>
                          {!it.all_day && it.start.slice(0, 10) === d && <span className="cal-time">{fmtTime(it.start)}</span>}{it.title}
                        </span>
                      ))}
                      {its.length > 3 && <span className="cal-more">+{its.length - 3}</span>}
                    </span>
                    {its.length > 0 && <span className="cal-dots" aria-hidden="true">{its.slice(0, 4).map((it) => <i key={it.id} className={`k-${it.kind}`} />)}</span>}
                  </button>
                );
              })}
            </div>
          )}
          {cal.loading && !cal.data && <Skeleton lines={4} />}
        </section>

        <section className="card stack cal-day-panel" aria-label={t("선택한 날의 일정")}>
          <div className="panel-title" style={{ marginBottom: 0 }}>
            <h2>{selected === today ? `${t("오늘")} · ` : ""}{selected.slice(5, 7)}/{selected.slice(8)} ({t(WEEK[weekday(selected)])})</h2>
            <button className="btn sm" onClick={() => openNew(selected)}>+ {t("추가")}</button>
          </div>
          {cal.loading && !cal.data ? <Skeleton lines={3} /> : dayItems.length === 0 ? (
            <p className="muted small" style={{ margin: 0 }}>{t("이 날에는 표시할 항목이 없습니다.")}</p>
          ) : (
            <ul className="cal-list">
              {dayItems.map((it) => (
                <li key={it.id} className={`cal-entry k-${it.kind}` + (it.done ? " done" : "")}>
                  <div className="row" style={{ gap: 6, alignItems: "baseline" }}>
                    <time className="cal-entry-time">{timeLabel(it, selected, t)}</time>
                    <span className="grow cal-entry-title">
                      {it.kind === "google" && it.link ? <a href={it.link} target="_blank" rel="noopener noreferrer">{it.title}</a>
                        : it.kind === "note" ? <Link to={`/notes?project=${it.project_id ?? ""}&note=${it.note_id}`}>{it.title}</Link>
                          : it.title}
                      {it.done && <span className="small muted"> ({t("완료")})</span>}
                    </span>
                    {it.editable && <>
                      <button className="btn sm ghost" onClick={() => openEdit(it)} aria-label={`${it.title} ${t("수정")}`}>{t("수정")}</button>
                      <button className="btn sm ghost" onClick={() => remove(it)} aria-label={`${it.title} ${t("삭제")}`}>{t("삭제")}</button>
                    </>}
                  </div>
                  <div className="small muted cal-entry-meta">
                    <span className={`cal-swatch k-${it.kind}`} aria-hidden="true" /> {it.kind === "google" ? it.calendar || "Google" : t(KIND_LABEL[it.kind as Kind])}
                    {it.kind === "google" && <> · {t("읽기 전용")}</>}
                    {it.location && <> · {it.location}</>}
                    {it.project && <> · {it.project}</>}
                    {it.kind === "todo" && <> · <Link to="/tasks">{t("할 일 목록")}</Link></>}
                  </div>
                  {it.memo && <p className="small" style={{ margin: "4px 0 0", whiteSpace: "pre-wrap" }}>{it.memo}</p>}
                </li>
              ))}
            </ul>
          )}
          <p className="small muted" style={{ margin: 0 }}>{t("Google 일정은 읽기 전용입니다. ‘내 일정’은 Pensieve에만 저장되며 Google 캘린더에는 기록되지 않습니다. 날짜를 두 번 누르면 바로 추가할 수 있습니다.")}</p>
        </section>
      </div>

      {form && (
        <Modal title={t(form.id ? "내 일정 수정" : "내 일정 추가")} onClose={() => setForm(null)}>
          <form className="stack" onSubmit={save}>
            <label className="stack" style={{ gap: 4 }}><span className="small">{t("제목")}</span>
              <input className="input" required autoFocus value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} maxLength={300} /></label>
            <label className="row small"><input type="checkbox" checked={form.all_day} onChange={(e) => setForm({ ...form, all_day: e.target.checked })} /> {t("종일")}</label>
            <div className="cal-form-grid">
              <label className="stack" style={{ gap: 4 }}><span className="small">{t("시작 날짜")}</span>
                <input type="date" className="input" required value={form.sdate} onChange={(e) => setForm({ ...form, sdate: e.target.value, edate: form.edate < e.target.value ? e.target.value : form.edate })} /></label>
              {!form.all_day && <label className="stack" style={{ gap: 4 }}><span className="small">{t("시작 시각")}</span>
                <input type="time" className="input" required value={form.stime} onChange={(e) => setForm({ ...form, stime: e.target.value })} /></label>}
              <label className="stack" style={{ gap: 4 }}><span className="small">{t(form.all_day ? "마지막 날" : "끝 날짜")}</span>
                <input type="date" className="input" min={form.sdate} value={form.edate} onChange={(e) => setForm({ ...form, edate: e.target.value })} /></label>
              {!form.all_day && <label className="stack" style={{ gap: 4 }}><span className="small">{t("끝 시각")} <span className="muted">({t("선택")})</span></span>
                <input type="time" className="input" value={form.etime} onChange={(e) => setForm({ ...form, etime: e.target.value })} /></label>}
            </div>
            <label className="stack" style={{ gap: 4 }}><span className="small">{t("장소")} <span className="muted">({t("선택")})</span></span>
              <input className="input" value={form.location} onChange={(e) => setForm({ ...form, location: e.target.value })} maxLength={300} /></label>
            <label className="stack" style={{ gap: 4 }}><span className="small">{t("연결된 프로젝트")}</span>
              <select className="select" value={form.project_id} onChange={(e) => setForm({ ...form, project_id: e.target.value })}>
                <option value="">{t("프로젝트 없음")}</option>
                {(projects.data || []).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
              </select></label>
            <label className="stack" style={{ gap: 4 }}><span className="small">{t("메모")} <span className="muted">({t("선택")})</span></span>
              <textarea className="textarea" rows={3} value={form.memo} onChange={(e) => setForm({ ...form, memo: e.target.value })} /></label>
            <div className="row" style={{ justifyContent: "flex-end" }}>
              <button type="button" className="btn" onClick={() => setForm(null)}>{t("취소")}</button>
              <button className="btn primary" disabled={saving}>{t(saving ? "저장 중…" : "저장")}</button>
            </div>
          </form>
        </Modal>
      )}
      <Toast msg={toast.msg} />
    </>
  );
}
