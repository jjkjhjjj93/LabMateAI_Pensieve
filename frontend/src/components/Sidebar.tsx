import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { NavLink, useLocation } from "react-router-dom";
import { Icon } from "./ui";

// 모든 메뉴와 하위 탭은 사이드바에 세로로 배치한다(상단 가로 탭 없음).
const MENU = [
  { to: "/", icon: "home", label: "홈", end: true },
  { to: "/interests", icon: "target", label: "관심 연구 영역" },
  { to: "/papers", icon: "search", label: "문헌 검색", sub: [
    { to: "/papers", label: "문헌 추천", end: true },
    { to: "/papers/search", label: "직접 검색" },
    { to: "/papers/extraction", label: "Figure · 데이터 추출" },
  ] },
  { to: "/tasks", icon: "tasks", label: "할 일 · 일정", sub: [
    { to: "/tasks", label: "할 일 · 일정 목록", end: true },
    { to: "/tasks/calendar", label: "캘린더" },
  ] },
  { to: "/notes", icon: "notes", label: "연구 노트" },
  { to: "/optimize", icon: "optimize", label: "실험 최적화", sub: [
    { to: "/optimize", label: "캠페인 목록", end: true },
    { to: "/optimize/new", label: "새 캠페인" },
  ] },
  { to: "/materials", icon: "flask", label: "물질 및 반응 정보", sub: [
    { to: "/materials", label: "물질정보", end: true },
    { to: "/materials/reaction", label: "반응정보" },
  ] },
  { to: "/safety", icon: "shield", label: "안전물질 · 법령", sub: [
    { to: "/safety", label: "MSDS 조회", end: true },
    { to: "/safety/laws", label: "법령 조회" },
  ] },
  { to: "/settings", icon: "settings", label: "설정" },
];

export default function Sidebar() {
  const { t } = useTranslation();
  const loc = useLocation();
  const [collapsed, setCollapsed] = useState(() => {
    try { return localStorage.getItem("pensieve.sidebar") === "collapsed"; } catch { return false; }
  });
  useEffect(() => {
    try { localStorage.setItem("pensieve.sidebar", collapsed ? "collapsed" : "open"); } catch { /* 무시 */ }
  }, [collapsed]);
  return (
    <aside className={"sidebar" + (collapsed ? " collapsed" : "")}>
      <div className="sidebar-head">
        <span className="brand">PENSIEVE</span>
        <button className="icon-btn" onClick={() => setCollapsed(!collapsed)} aria-expanded={!collapsed}
          aria-controls="main-nav" aria-label={t(collapsed ? "사이드바 펼치기" : "사이드바 접기")}
          title={t(collapsed ? "사이드바 펼치기" : "사이드바 접기")}>
          <Icon name={collapsed ? "chevronRight" : "chevronLeft"} />
        </button>
      </div>
      <nav aria-label={t("주 메뉴")}>
        <ul className="nav" id="main-nav">
          {MENU.map((m) => {
            const open = m.sub && (loc.pathname === m.to || loc.pathname.startsWith(m.to + "/"));
            return (
              <li key={m.to}>
                <NavLink to={m.to} end={m.end || !!m.sub} title={t(m.label)}
                  className={({ isActive }) => (isActive || (open && collapsed) ? "active" : "")}>
                  <Icon name={m.icon} />
                  <span className="label">{t(m.label)}</span>
                </NavLink>
                {open && (
                  <ul className="nav sub" style={{ padding: "2px 0 4px" }}>
                    {m.sub!.map((s) => (
                      <li key={s.to}><NavLink to={s.to} end={s.end} className={({ isActive }) => (isActive ? "active" : "")}>{t(s.label)}</NavLink></li>
                    ))}
                  </ul>
                )}
              </li>
            );
          })}
        </ul>
      </nav>
      <div className="sidebar-foot">{t("연구 기록을 한곳에")}</div>
    </aside>
  );
}
