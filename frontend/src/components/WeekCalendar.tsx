import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { todayStr } from "../api";
import { addDays, daysOf, fmtTime, KIND_LABEL, Kind, LAYERS, loadLayers, weekday, WEEK } from "../calendarUtils";
import { useApi } from "../hooks";
import { ErrorNote, Skeleton } from "./ui";

/** 홈 화면 주간 일정: Google 캘린더(읽기 전용) + 내 일정·할 일 마감·마일스톤을 한 주 단위로 보여준다.
 *  표시 항목(레이어)은 캘린더 화면에서 고른 설정을 그대로 따른다. */
export default function WeekCalendar() {
  const { t } = useTranslation();
  const today = todayStr();
  const [weekStart, setWeekStart] = useState(addDays(today, -weekday(today)));
  const end = addDays(weekStart, 7);
  const cal = useApi<any>(`/calendar/range?start=${weekStart}&end=${end}`);
  const layers = useMemo(loadLayers, []);
  const days = Array.from({ length: 7 }, (_, i) => addDays(weekStart, i));
  const byDay = useMemo(() => {
    const m: Record<string, any[]> = {};
    (cal.data?.items || []).filter((it: any) => layers.includes(it.kind)).forEach((it: any) => {
      daysOf(it, weekStart, end).forEach((d) => (m[d] ||= []).push(it));
    });
    return m;
  }, [cal.data, layers, weekStart, end]);
  const isThisWeek = today >= weekStart && today < end;
  const g = cal.data?.google;
  const total = Object.values(byDay).reduce((n, l) => n + l.length, 0);
  const md = (d: string) => `${Number(d.slice(5, 7))}/${Number(d.slice(8))}`;

  return (
    <div className="week-cal">
      <div className="panel-title" style={{ marginBottom: 8 }}>
        <h2>{t("주간 일정")} <span className="small muted" style={{ fontWeight: 400 }}>{md(weekStart)} – {md(addDays(weekStart, 6))}</span></h2>
        <div className="row" style={{ gap: 4 }}>
          <button className="btn sm ghost" onClick={() => setWeekStart(addDays(weekStart, -7))} aria-label={t("이전 주")}>‹</button>
          {!isThisWeek && <button className="btn sm ghost" onClick={() => setWeekStart(addDays(today, -weekday(today)))}>{t("이번 주")}</button>}
          <button className="btn sm ghost" onClick={() => setWeekStart(addDays(weekStart, 7))} aria-label={t("다음 주")}>›</button>
          <Link to="/tasks/calendar" className="small" style={{ marginLeft: 4 }}>{t("캘린더 보기")}</Link>
        </div>
      </div>

      {/* 요일 띠: 날짜와 항목 수(점) */}
      <div className="week-strip" aria-hidden="true">
        {days.map((d) => {
          const its = byDay[d] || [];
          const wd = weekday(d);
          return (
            <div key={d} className={"week-strip-day" + (d === today ? " today" : "") + (wd === 0 ? " sun" : wd === 6 ? " sat" : "")}>
              <span className="wd">{t(WEEK[wd])}</span>
              <span className="dn">{Number(d.slice(8))}</span>
              <span className="cal-dots">{its.slice(0, 4).map((it) => <i key={it.id} className={`k-${it.kind}`} />)}</span>
            </div>
          );
        })}
      </div>

      {cal.loading && !cal.data ? <Skeleton lines={4} /> : cal.error ? <ErrorNote message={cal.error} onRetry={cal.reload} /> : (
        <ol className="week-list" aria-label={t("주간 일정")}>
          {days.map((d) => {
            const its = byDay[d] || [];
            const wd = weekday(d);
            const past = d < today;
            return (
              <li key={d} className={"week-row" + (d === today ? " today" : "") + (past ? " past" : "")}>
                <div className={"week-row-date" + (wd === 0 ? " sun" : wd === 6 ? " sat" : "")}>
                  <span>{t(WEEK[wd])}</span><strong>{Number(d.slice(8))}</strong>
                  {d === today && <span className="sr-only">{t("오늘")}</span>}
                </div>
                <div className="week-row-items">
                  {its.length === 0 ? <span className="muted small">—</span> : its.map((it) => (
                    <div key={it.id} className={`week-item k-${it.kind}` + (it.done ? " done" : "")}
                      title={`${t(KIND_LABEL[it.kind as Kind])}${it.location ? " · " + it.location : ""}${it.project ? " · " + it.project : ""}`}>
                      <span className="week-item-time">{it.all_day ? t("종일") : it.start.slice(0, 10) === d ? fmtTime(it.start) : t("계속")}</span>
                      <span className="week-item-title">
                        {it.kind === "google" && it.link ? <a href={it.link} target="_blank" rel="noopener noreferrer">{it.title}</a> : it.title}
                      </span>
                    </div>
                  ))}
                </div>
              </li>
            );
          })}
        </ol>
      )}

      <div className="week-legend small muted">
        {LAYERS.filter((l) => layers.includes(l.kind)).map((l) => (
          <span key={l.kind}><span className={`cal-swatch k-${l.kind}`} aria-hidden="true" /> {t(l.label)}</span>
        ))}
      </div>
      {g && !g.connected && (
        <p className="small muted" style={{ margin: "6px 0 0" }}>
          {t("Google 캘린더는 연결되지 않았습니다.")} <Link to="/settings">{t("설정 → 캘린더 연동")}</Link>
          {total === 0 && <> · <Link to="/tasks/calendar">{t("캘린더")}</Link>{t("에서 내 일정을 추가할 수 있습니다.")}</>}
        </p>
      )}
      {g?.reauth_required && <p className="notice warn" style={{ marginTop: 6 }}>{t("Google 연결이 만료되었습니다.")} <Link to="/settings">{t("다시 연결")}</Link></p>}
      {g?.error && <p className="small" style={{ color: "var(--color-danger)", margin: "6px 0 0" }}>{t("Google 일정을 읽지 못했습니다")}: {g.error}</p>}
    </div>
  );
}
