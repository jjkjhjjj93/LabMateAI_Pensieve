import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { api } from "../api";
import { useApi } from "../hooks";
import { Empty, ErrorNote, Skeleton } from "./ui";

const PRIO: Record<string, string> = { high: "높음", normal: "보통", low: "낮음" };
// 서버가 앱 시간대(기본 Asia/Seoul)로 바꿔 보낸 시각을 그대로 표시한다.
// 브라우저 시간대로 다시 바꾸면 PC 시간대 설정에 따라 시각이 어긋난다.
export const fmtTime = (iso: string) => (/T(\d{2}:\d{2})/.exec(iso)?.[1] ?? iso);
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
    <section className="card" aria-label={t("오늘 할 일과 일정")}>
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
      <div className="panel-title" style={{ marginTop: 20 }}><h2>{t("오늘 일정")}</h2><Link to="/tasks/calendar" className="small">{t("캘린더 보기")}</Link></div>
      {soon.length > 0 && <div className="notice warn" role="alert" style={{ marginBottom: 8 }}>{t("곧 시작")}: {soon.map((e) => `${fmtTime(e.start)} ${e.title}`).join(", ")}</div>}
      {cal.loading ? <Skeleton lines={2} /> : cal.error ? <ErrorNote message={cal.error} onRetry={cal.reload} /> :
        !cal.data.connected ? (cal.data.events.length > 0 ? <>
          <EventList events={cal.data.events} />
          <p className="small muted" style={{ marginTop: 6 }}>{t("Google 캘린더는 연결되지 않았습니다.")} <Link to="/settings">{t("설정 → 캘린더 연동")}</Link></p>
        </> : (
          <Empty title={t("캘린더가 연결되지 않았습니다")}>
            <Link to="/settings">{t("설정 → 캘린더 연동")}</Link>{t("에 Google 캘린더의 iCal 비공개 주소를 붙여 넣으면 오늘 일정이 여기에 표시됩니다.")}
            {" "}<Link to="/tasks/calendar">{t("캘린더")}</Link>{t("에서 Pensieve에만 저장되는 ‘내 일정’도 추가할 수 있습니다.")}
          </Empty>
        )) : cal.data.reauth_required ? <div className="notice warn">{t("Google 연결이 만료되었습니다.")} <Link to="/settings">{t("다시 연결")}</Link></div> :
          cal.data.error ? <ErrorNote message={cal.data.error} onRetry={cal.reload} /> :
            cal.data.events.length === 0 ? <Empty title={t("오늘 일정이 없습니다")} /> : <EventList events={cal.data.events} />}
      {cal.data?.errors?.length > 0 && !cal.data.error && (
        <p className="small muted" style={{ marginTop: 6 }}>※ {t("일부 캘린더를 읽지 못했습니다")}: {cal.data.errors.map((e: any) => e.label).join(", ")} — <Link to="/settings">{t("설정에서 확인")}</Link></p>
      )}
    </section>
  );
}
