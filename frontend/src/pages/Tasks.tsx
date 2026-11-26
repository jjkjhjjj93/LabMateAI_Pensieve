import { FormEvent, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { api, todayStr } from "../api";
import { EventList, useUpcomingAlert } from "../components/TodayPanel";
import { Empty, ErrorNote, PageHead, Skeleton, Toast } from "../components/ui";
import { useApi, useToast } from "../hooks";

const PRIO: [string, string][] = [["high", "높음"], ["normal", "보통"], ["low", "낮음"]];

export default function Tasks() {
  const { t } = useTranslation();
  const todos = useApi<any[]>("/todos");
  const projects = useApi<any[]>("/projects");
  const cands = useApi<any[]>("/notes/todo-candidates");
  const cal = useApi<any>("/calendar/upcoming?days=7");
  const settings = useApi<any>("/settings");
  const [form, setForm] = useState({ title: "", priority: "normal", due_date: todayStr(), project_id: "" });
  const [show, setShow] = useState("open");
  const [projFilter, setProjFilter] = useState("");
  const toast = useToast();
  const soon = useUpcomingAlert(cal.data?.events);
  const pname = (id: number | null) => projects.data?.find((p) => p.id === id)?.name;

  const add = async (e: FormEvent) => {
    e.preventDefault();
    if (!form.title.trim()) return;
    await api.post("/todos", { ...form, title: form.title.trim(), due_date: form.due_date || null, project_id: form.project_id ? Number(form.project_id) : null });
    setForm({ ...form, title: "" }); todos.reload(true);
  };
  const update = async (td: any, patch: any) => { await api.put(`/todos/${td.id}`, { ...td, ...patch }); todos.reload(true); };
  const adopt = async (c: any) => {
    await api.post("/todos", { title: c.title, origin: "note", origin_ref: c.ref, project_id: c.project_id, due_date: todayStr() });
    todos.reload(true); cands.reload(true);
  };
  const syncTasks = async () => {
    try { const r = await api.post("/todos/sync-google"); toast.show(t("Google Tasks에서 {{n}}건을 가져왔습니다.", { n: r.imported })); todos.reload(true); }
    catch (e: any) { toast.show(e.message); }
  };
  const list = (todos.data || []).filter((td) => (show === "all" || (show === "open") === !td.done) && (!projFilter || String(td.project_id) === projFilter));
  const today = todayStr();
  const byDay: Record<string, any[]> = {};
  (cal.data?.events || []).forEach((e: any) => { (byDay[e.start.slice(0, 10)] ||= []).push(e); });
  const askNotify = () => "Notification" in window && Notification.requestPermission().then((p) => toast.show(p === "granted" ? t("일정 알림을 켰습니다.") : t("브라우저에서 알림이 차단되어 있습니다.")));

  return (
    <>
      <PageHead title={t("할 일 · 일정")} desc={t("할 일은 이 앱에 저장되고, 일정은 연결한 캘린더에서 읽기 전용으로 가져옵니다.")}>
        <Link className="btn" to="/tasks/calendar">{t("캘린더로 보기")}</Link>
      </PageHead>
      <div className="two-col">
        <div className="stack" style={{ gap: 24 }}>
          <section className="card stack" aria-label={t("할 일")}>
            <div className="panel-title" style={{ marginBottom: 0 }}><h2>{t("할 일")}</h2>
              <div className="row">
                <label className="sr-only" htmlFor="todo-show">{t("표시")}</label>
                <select id="todo-show" className="select" value={show} onChange={(e) => setShow(e.target.value)}>
                  <option value="open">{t("미완료")}</option><option value="done">{t("완료")}</option><option value="all">{t("전체")}</option>
                </select>
                <label className="sr-only" htmlFor="todo-proj">{t("프로젝트")}</label>
                <select id="todo-proj" className="select" value={projFilter} onChange={(e) => setProjFilter(e.target.value)}>
                  <option value="">{t("모든 프로젝트")}</option>
                  {(projects.data || []).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
                </select>
              </div>
            </div>
            <form className="row" onSubmit={add}>
              <label className="sr-only" htmlFor="todo-title">{t("새 할 일")}</label>
              <input id="todo-title" className="input grow" style={{ width: "auto", minWidth: 180 }} placeholder={t("새 할 일")} value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} />
              <select className="select" aria-label={t("우선순위")} value={form.priority} onChange={(e) => setForm({ ...form, priority: e.target.value })}>
                {PRIO.map(([v, l]) => <option key={v} value={v}>{t("우선순위")}: {t(l)}</option>)}
              </select>
              <input type="date" className="input" style={{ width: "auto" }} aria-label={t("마감일")} value={form.due_date} onChange={(e) => setForm({ ...form, due_date: e.target.value })} />
              <select className="select" aria-label={t("연결된 프로젝트")} value={form.project_id} onChange={(e) => setForm({ ...form, project_id: e.target.value })}>
                <option value="">{t("프로젝트 없음")}</option>
                {(projects.data || []).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
              </select>
              <button className="btn primary">{t("추가")}</button>
            </form>
            {todos.loading ? <Skeleton lines={5} /> : todos.error ? <ErrorNote message={todos.error} onRetry={todos.reload} /> :
              list.length === 0 ? <Empty title={t("표시할 할 일이 없습니다")} /> : (
                <ul style={{ listStyle: "none", margin: 0, padding: 0 }}>
                  {list.map((td) => (
                    <li key={td.id} className={"todo-item" + (td.done ? " done" : "")}>
                      <input type="checkbox" id={`todo-${td.id}`} checked={td.done} onChange={() => update(td, { done: !td.done })} />
                      <label htmlFor={`todo-${td.id}`} className="grow title">{td.title}
                        <span className="small muted"> {td.due_date && <>· <span className={!td.done && td.due_date < today ? "prio-high" : ""}>{td.due_date}{!td.done && td.due_date < today ? ` (${t("지남")})` : ""}</span></>}
                          {pname(td.project_id) && <> · {pname(td.project_id)}</>}{td.origin !== "manual" && <> · {td.origin === "note" ? t("노트에서") : "Google Tasks"}</>}</span></label>
                      <select className="select small" aria-label={`${td.title} ${t("우선순위")}`} value={td.priority} onChange={(e) => update(td, { priority: e.target.value })}>
                        {PRIO.map(([v, l]) => <option key={v} value={v}>{t(l)}</option>)}
                      </select>
                      <button className="icon-btn" aria-label={`${td.title} ${t("삭제")}`} onClick={async () => { await api.del(`/todos/${td.id}`); todos.reload(true); }}>✕</button>
                    </li>
                  ))}
                </ul>
              )}
            {settings.data?.values.google_tasks_sync === "true" && settings.data.google.connected &&
              <button className="btn" style={{ alignSelf: "flex-start" }} onClick={syncTasks}>{t("Google Tasks에서 가져오기")}</button>}
          </section>
          <section className="card stack" aria-label={t("노트에서 찾은 할 일 후보")}>
            <div className="panel-title" style={{ marginBottom: 0 }}><h2>{t("노트에서 찾은 할 일 후보")}</h2><span className="small muted">{t("미완료 체크박스 · “TODO:” 표기")}</span></div>
            {cands.loading ? <Skeleton /> : cands.error ? <ErrorNote message={cands.error} onRetry={cands.reload} /> :
              cands.data!.length === 0 ? <Empty title={t("제안할 후보가 없습니다")}>{t("노트에 “- [ ] 할 일” 또는 “TODO: 할 일”을 적으면 여기에 나타납니다.")}</Empty> : (
                <ul style={{ listStyle: "none", margin: 0, padding: 0 }}>
                  {cands.data!.map((c) => (
                    <li className="todo-item" key={c.ref}>
                      <span className="grow">{c.title} <span className="small muted">· <Link to={`/notes?project=${c.project_id ?? ""}&note=${c.note_id}`}>{c.note_title}</Link> ({c.note_date})</span></span>
                      <button className="btn sm" onClick={() => adopt(c)}>{t("오늘 할 일로 추가")}</button>
                    </li>
                  ))}
                </ul>
              )}
          </section>
        </div>
        <section className="card stack" aria-label={t("일정")}>
          <div className="panel-title" style={{ marginBottom: 0 }}><h2>{t("일정")} <span className="small muted">{t("앞으로 7일")}</span></h2>
            {"Notification" in window && Notification.permission === "default" && cal.data?.connected && <button className="btn sm" onClick={askNotify}>{t("알림 켜기")}</button>}</div>
          {soon.length > 0 && <div className="notice warn" role="alert">{t("곧 시작")}: {soon.map((e) => e.title).join(", ")}</div>}
          {cal.loading ? <Skeleton lines={5} /> : cal.error ? <ErrorNote message={cal.error} onRetry={cal.reload} /> :
            !cal.data.connected && Object.keys(byDay).length === 0 ? (
              <Empty title={t("캘린더가 연결되지 않았습니다")}>
                {t("설정 → 캘린더 연동에 Google 캘린더의 iCal 비공개 주소를 붙여 넣으면 됩니다(OAuth·API 키 불필요).")} <Link to="/settings">{t("설정으로 이동")}</Link>
              </Empty>
            ) : cal.data.reauth_required ? <div className="notice warn">{t("Google 연결이 만료되었습니다.")} <Link to="/settings">{t("다시 연결")}</Link></div> :
              cal.data.error ? <ErrorNote message={cal.data.error} onRetry={cal.reload} /> :
                Object.keys(byDay).length === 0 ? <Empty title={t("앞으로 7일간 일정이 없습니다")} /> :
                  Object.entries(byDay).map(([day, evs]) => (
                    <div key={day}><h3 style={{ marginBottom: 4 }}>{day === today ? `${t("오늘")} (${day})` : day}</h3><EventList events={evs} /></div>
                  ))}
          {cal.data?.errors?.length > 0 && !cal.data.error && <p className="small muted">※ {t("일부 캘린더를 읽지 못했습니다")}: {cal.data.errors.map((e: any) => `${e.label} — ${e.message}`).join(" / ")}</p>}
          <p className="small muted">{t("Google 일정은 읽기 전용으로 가져옵니다. Pensieve에만 저장되는 ‘내 일정’은")} <Link to="/tasks/calendar">{t("캘린더")}</Link>{t("에서 추가할 수 있습니다.")}</p>
        </section>
      </div>
      <Toast msg={toast.msg} />
    </>
  );
}
