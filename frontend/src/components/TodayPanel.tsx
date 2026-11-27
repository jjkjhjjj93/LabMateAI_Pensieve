import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { api } from "../api";
import { useApi } from "../hooks";
import WeekCalendar from "./WeekCalendar";
import { Empty, ErrorNote, Skeleton } from "./ui";

const PRIO: Record<string, string> = { high: "높음", normal: "보통", low: "낮음" };
import { fmtTime } from "../calendarUtils";
export { fmtTime };
const msOf = (iso: string) => new Date(iso).getTime();

export function EventList({ events }: { events: any[] }) {
  const { t } = useTranslation();
  return (
    <ul style={{ listStyle: "none", margin: 0, padding: 0 }}>
      {events.map((e) => (
        <li className="event" key={e.id + e.start}>
          <time>{e.all_day ? t("종일") : `${fmtTime(e.start)}${e.end ? "–" + fmtTime(e.end) : ""}`}</time>
          <span className="grow">{e.link ? <a href={e.link} target="_blank" rel="noopener noreferrer">{e.title}</a> : e.title}
            {e.location && <span className="muted small"> · {e.location}</span>}
            {e.calendar && <span className="muted small"> · {e.calendar}</span>}
            {e.kind === "event" && !e.calendar && <span className="muted small"> · {t("내 일정")}</span>}</span>
        </li>
      ))}
    </ul>
  );
}

/** 다가오는 일정 알림: 15분 안에 시작하는 일정을 배너와 (허용된 경우) 브라우저 알림으로 알려준다. */
export function useUpcomingAlert(events: any[] | undefined) {
  const [soon, setSoon] = useState<any[]>([]);
  useEffect(() => {
    const check = () => {
      const now = Date.now();
      const list = (events || []).filter((e) => !e.all_day && msOf(e.start) - now > 0 && msOf(e.start) - now <= 15 * 60000);
      setSoon(list);
      if ("Notification" in window && Notification.permission === "granted") {
        list.forEach((e) => {
          const key = `pensieve.notified.${e.id}.${e.start}`;
          try {
            if (!sessionStorage.getItem(key)) { new Notification("곧 시작하는 일정", { body: `${fmtTime(e.start)} ${e.title}` }); sessionStorage.setItem(key, "1"); }
          } catch { /* 알림 실패는 무시 */ }
        });
      }
    };
    check();
    const id = window.setInterval(check, 60000);
    return () => window.clearInterval(id);
  }, [events]);
  return soon;
}

export default function TodayPanel() {
  const { t } = useTranslation();
  const todos = useApi<any[]>("/todos?scope=today");
  const cal = useApi<any>("/calendar/today");
  const soon = useUpcomingAlert(cal.data?.events);
  useEffect(() => { const id = window.setInterval(() => cal.reload(true), 5 * 60000); return () => window.clearInterval(id); }, [cal.reload]);
  const toggle = async (td: any) => { await api.put(`/todos/${td.id}`, { ...td, done: !td.done }); todos.reload(true); };

  return (
    <section className="card" aria-label={t("오늘 할 일과 주간 일정")}>
      <div className="panel-title"><h2>{t("오늘 할 일")}</h2><Link to="/tasks" className="small">{t("전체 보기")}</Link></div>
      {todos.loading ? <Skeleton lines={3} /> : todos.error ? <ErrorNote message={todos.error} onRetry={todos.reload} /> :
        todos.data!.length === 0 ? <Empty title={t("오늘 할 일이 없습니다")}>{t("‘할 일 · 일정’에서 새 할 일을 추가해 보세요.")}</Empty> : (
          <ul style={{ listStyle: "none", margin: 0, padding: 0 }}>
            {todos.data!.slice(0, 6).map((td) => (
              <li className="todo-item" key={td.id}>
                <input type="checkbox" id={`home-todo-${td.id}`} checked={td.done} onChange={() => toggle(td)} />
                <label htmlFor={`home-todo-${td.id}`} className="grow title">{td.title}</label>
                <span className={"small " + (td.priority === "high" ? "prio-high" : "muted")}>{t(PRIO[td.priority])}</span>
              </li>
            ))}
          </ul>
        )}
      <div style={{ marginTop: 20 }}>
        {soon.length > 0 && <div className="notice warn" role="alert" style={{ marginBottom: 8 }}>{t("곧 시작")}: {soon.map((e) => `${fmtTime(e.start)} ${e.title}`).join(", ")}</div>}
        <WeekCalendar />
      </div>
    </section>
  );
}
