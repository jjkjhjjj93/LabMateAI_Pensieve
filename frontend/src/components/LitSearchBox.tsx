import { FormEvent, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { useNavigate } from "react-router-dom";
import { api } from "../api";
import { Icon } from "./ui";

export const YEAR_OPTIONS: [number, string][] = [[1, "최근 1년"], [3, "최근 3년"], [5, "최근 5년"], [10, "최근 10년"], [0, "전체 기간"]];

/** 문헌 직접 검색 입력창(홈·직접 검색 화면 공용). 검색을 시작하면 결과 화면(/papers/search?id=)으로 이동한다. */
export default function LitSearchBox({ initialQuery = "", initialYears = 5, autoFocus = false, compact = false, onStarted }: {
  initialQuery?: string; initialYears?: number; autoFocus?: boolean; compact?: boolean;
  onStarted?: (searchId: number, jobId: number) => void;
}) {
  const { t } = useTranslation();
  const nav = useNavigate();
  const [q, setQ] = useState(initialQuery);
  const [years, setYears] = useState(initialYears);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { setQ(initialQuery); }, [initialQuery]);
  useEffect(() => { setYears(initialYears); }, [initialYears]);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const query = q.trim();
    if (query.length < 2) { setErr(t("검색어를 두 글자 이상 입력해 주세요.")); return; }
    setBusy(true); setErr(null);
    try {
      const r = await api.post("/papers/search", { query, years });
      if (onStarted) onStarted(r.search_id, r.job_id); else nav(`/papers/search?id=${r.search_id}`);
    } catch (e2: any) { setErr(e2.message); } finally { setBusy(false); }
  };

  return (
    <form className={"lit-search" + (compact ? " compact" : "")} onSubmit={submit} role="search" aria-label={t("문헌 검색")}>
      <div className="lit-search-bar">
        <span className="lit-search-icon"><Icon name="search" size={18} /></span>
        <label className="sr-only" htmlFor={compact ? "lit-q-home" : "lit-q"}>{t("검색어")}</label>
        <input id={compact ? "lit-q-home" : "lit-q"} className="lit-search-input" value={q} autoFocus={autoFocus} maxLength={500}
          placeholder={t("찾고 싶은 문헌을 문장이나 키워드로 입력하세요 (예: CO2를 메탄올로 전환하는 구리 촉매)")}
          onChange={(e) => setQ(e.target.value)} />
        <label className="sr-only" htmlFor={compact ? "lit-y-home" : "lit-y"}>{t("기간")}</label>
        <select id={compact ? "lit-y-home" : "lit-y"} className="lit-search-select" value={years} onChange={(e) => setYears(Number(e.target.value))}>
          {YEAR_OPTIONS.map(([v, l]) => <option key={v} value={v}>{t(l)}</option>)}
        </select>
        <button className="btn primary lit-search-btn" disabled={busy}>{t(busy ? "시작 중…" : "검색")}</button>
      </div>
      {err && <p className="small" role="alert" style={{ color: "var(--color-danger)", margin: "6px 0 0" }}>{err}</p>}
    </form>
  );
}
