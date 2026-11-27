// 통합 캘린더 공용 계산(캘린더 화면·홈 주간 일정).
// 날짜는 모두 서버(앱 시간대)가 준 YYYY-MM-DD 문자열로 다룬다. 브라우저 시간대로 바꾸지 않는다.

// 서버가 앱 시간대(기본 Asia/Seoul)로 바꿔 보낸 시각을 그대로 표시한다.
// 브라우저 시간대로 다시 바꾸면 PC 시간대 설정에 따라 시각이 어긋난다.
export const fmtTime = (iso: string) => (/T(\d{2}:\d{2})/.exec(iso)?.[1] ?? iso);

export type Kind = "google" | "event" | "todo" | "milestone" | "note";
export const LAYERS: { kind: Kind; label: string; desc: string }[] = [
  { kind: "google", label: "Google 캘린더", desc: "읽기 전용" },
  { kind: "event", label: "내 일정", desc: "Pensieve에 저장" },
  { kind: "todo", label: "할 일 마감", desc: "마감일이 있는 할 일" },
  { kind: "milestone", label: "마일스톤", desc: "프로젝트 마일스톤" },
  { kind: "note", label: "연구 노트", desc: "노트 작성일" },
];
export const KIND_LABEL: Record<Kind, string> = { google: "Google", event: "내 일정", todo: "할 일", milestone: "마일스톤", note: "노트" };
export const WEEK = ["일", "월", "화", "수", "목", "금", "토"];
export const LAYER_KEY = "pensieve.calendar.layers";
export const DEFAULT_ON: Kind[] = ["google", "event", "todo", "milestone"];

// ---- 날짜 문자열 계산(UTC 기준으로만 더하고 빼므로 시간대 영향 없음) ----
export const toUTC = (s: string) => { const [y, m, d] = s.split("-").map(Number); return Date.UTC(y, m - 1, d); };
export const fromUTC = (ms: number) => new Date(ms).toISOString().slice(0, 10);
export const addDays = (s: string, n: number) => fromUTC(toUTC(s) + n * 86400000);
export const weekday = (s: string) => new Date(toUTC(s)).getUTCDay();
export const monthStart = (s: string) => s.slice(0, 8) + "01";
export const addMonths = (s: string, n: number) => {
  const [y, m] = s.split("-").map(Number);
  const d = new Date(Date.UTC(y, m - 1 + n, 1));
  return d.toISOString().slice(0, 10);
};

/** 항목이 걸쳐 있는 날짜들(화면 범위 안에서). 종일 일정의 end 는 배타적, 시간 일정은 끝 시각이 속한 날까지. */
export function daysOf(it: any, from: string, to: string): string[] {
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

export function timeLabel(it: any, day: string, t: (k: string) => string) {
  if (it.all_day) return t("종일");
  const s = it.start.slice(0, 10);
  if (day !== s) return t("계속");
  return fmtTime(it.start) + (it.end && it.end.slice(0, 10) === s ? "–" + fmtTime(it.end) : "");
}

export function loadLayers(): Kind[] {
  try { const v = JSON.parse(localStorage.getItem(LAYER_KEY) || "null"); if (Array.isArray(v)) return v; } catch { /* 무시 */ }
  return DEFAULT_ON;
}

