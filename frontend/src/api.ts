// 백엔드 API 클라이언트
const BASE = "/api/v1";

export class ApiError extends Error {
  status: number;
  detail: any;
  constructor(status: number, detail: any) {
    super(typeof detail === "string" ? detail : detail?.message || `요청에 실패했습니다 (HTTP ${status})`);
    this.status = status;
    this.detail = detail;
  }
}

async function request<T = any>(method: string, path: string, body?: unknown, form?: FormData): Promise<T> {
  let res: Response;
  try {
    res = await fetch(BASE + path, {
      method,
      headers: body !== undefined ? { "Content-Type": "application/json" } : undefined,
      body: form ?? (body !== undefined ? JSON.stringify(body) : undefined),
    });
  } catch {
    throw new ApiError(0, "서버에 연결할 수 없습니다. 백엔드가 실행 중인지 확인하세요.");
  }
  if (!res.ok) {
    let detail: any = null;
    try { detail = (await res.json()).detail; } catch { /* 본문 없음 */ }
    if (Array.isArray(detail)) detail = "입력값을 확인해 주세요.";
    throw new ApiError(res.status, detail ?? `요청에 실패했습니다 (HTTP ${res.status})`);
  }
  return res.json();
}

export const api = {
  get: <T = any>(p: string) => request<T>("GET", p),
  post: <T = any>(p: string, body: unknown = {}) => request<T>("POST", p, body),
  put: <T = any>(p: string, body: unknown) => request<T>("PUT", p, body),
  patch: <T = any>(p: string, body: unknown) => request<T>("PATCH", p, body),
  del: <T = any>(p: string) => request<T>("DELETE", p),
  upload: <T = any>(p: string, form: FormData) => request<T>("POST", p, undefined, form),
  url: (p: string) => BASE + p,
};

export function qs(params: Record<string, string | number | boolean | null | undefined>): string {
  const u = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => { if (v !== null && v !== undefined && v !== "") u.set(k, String(v)); });
  const s = u.toString();
  return s ? "?" + s : "";
}

/** 서버의 시각(UTC, 시간대 표기 없음)을 지역 시각 문자열로 */
export function fmtDateTime(s?: string | null): string {
  if (!s) return "";
  const d = new Date(/[zZ]|[+-]\d\d:\d\d$/.test(s) ? s : s + "Z");
  return d.toLocaleString("ko-KR", { dateStyle: "medium", timeStyle: "short" });
}
export const fmtDate = (s?: string | null) => (s ? s.slice(0, 10) : "");
export const todayStr = () => { const d = new Date(); d.setMinutes(d.getMinutes() - d.getTimezoneOffset()); return d.toISOString().slice(0, 10); };
