import { FormEvent, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { api } from "../api";
import { useApi } from "../hooks";
import { Empty, Icon, Skeleton } from "./ui";

type Citation = { n: number; label: string; snippet: string; link: string; source_type: string };
type Msg = { role: "user" | "assistant"; content: string; citations?: Citation[];
  meta?: { notices?: string[]; date_filter?: string[] | null; numeric?: boolean; nearest?: { label: string; link: string }[] } };

/** 내 기록 기반 Q&A. 홈 화면과 노트 탭이 같은 컴포넌트·같은 백엔드를 쓴다. */
export default function RagChat({ fixedProjectId, heading = true }: { fixedProjectId?: number; heading?: boolean }) {
  const { t } = useTranslation();
  const projects = useApi<any[]>(fixedProjectId ? null : "/projects");
  const sessions = useApi<any[]>("/chat/sessions");
  const [scope, setScope] = useState<number | "">(fixedProjectId ?? "");
  const [sessionId, setSessionId] = useState<number | null>(null);
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const logRef = useRef<HTMLDivElement>(null);

  useEffect(() => { setScope(fixedProjectId ?? ""); setSessionId(null); setMsgs([]); }, [fixedProjectId]);
  useEffect(() => { logRef.current?.scrollTo({ top: logRef.current.scrollHeight }); }, [msgs, busy]);

  const openSession = async (id: number) => {
    const s = await api.get(`/chat/sessions/${id}`);
    setSessionId(s.id); setMsgs(s.messages); if (!fixedProjectId) setScope(s.project_id ?? "");
  };
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const q = text.trim();
    if (!q || busy) return;
    setBusy(true); setError(null); setText("");
    setMsgs((m) => [...m, { role: "user", content: q }]);
    try {
      let sid = sessionId;
      if (!sid) { sid = (await api.post("/chat/sessions", { project_id: scope || null })).id; setSessionId(sid); }
      const r = await api.post(`/chat/sessions/${sid}/messages`, { content: q, project_id: scope || null, set_scope: true });
      setMsgs((m) => [...m, r.message]);
      sessions.reload(true);
    } catch (err: any) { setError(err.message); } finally { setBusy(false); }
  };
  const visibleSessions = (sessions.data || []).filter((s) => !fixedProjectId || s.project_id === fixedProjectId);

  return (
    <section className="chat" aria-label={t("내 기록에 질문하기")}>
      {heading && <div className="panel-title" style={{ marginBottom: 0 }}><h2>{t("내 기록에 질문하기")}</h2></div>}
      <div className="row">
        {!fixedProjectId && (
          <label className="row small muted">{t("범위")}
            <select className="select" value={scope} onChange={(e) => setScope(e.target.value ? Number(e.target.value) : "")}>
              <option value="">{t("전체 연구 기록")}</option>
              {(projects.data || []).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
            </select>
          </label>
        )}
        <label className="row small muted"><span className="sr-only">{t("이전 대화")}</span>
          <select className="select" value={sessionId ?? ""} onChange={(e) => e.target.value ? openSession(Number(e.target.value)) : (setSessionId(null), setMsgs([]))}>
            <option value="">{t("새 대화")}</option>
            {visibleSessions.map((s) => <option key={s.id} value={s.id}>{s.title}</option>)}
          </select>
        </label>
      </div>
      <div className="chat-log" ref={logRef} aria-live="polite">
        {msgs.length === 0 && !busy && (
          <Empty title={t("연구 노트와 첨부 파일에 근거해 답합니다")}>
            {t("예: “지난달 스크리닝 실험의 조건은?”, “A 조건의 평균 수율은?”")}
          </Empty>
        )}
        {msgs.map((m, i) => (
          <div key={i} className={"msg " + m.role}>
            {m.content}
            {m.role === "assistant" && (m.meta?.date_filter || m.meta?.numeric) && (
              <div className="row" style={{ marginTop: 6 }}>
                {m.meta?.date_filter && <span className="tag info">{t("날짜 필터")} {m.meta.date_filter[0]} ~ {m.meta.date_filter[1]}</span>}
                {m.meta?.numeric && <span className="tag info">{t("데이터 파일 직접 계산")}</span>}
              </div>
            )}
            {m.citations && m.citations.length > 0 && (
              <div style={{ marginTop: 6 }}>
                {m.citations.map((c) => (
                  <Link key={c.n} to={c.link} className="cite" title={c.snippet}>[{c.n}] {c.label}</Link>
                ))}
              </div>
            )}
            {m.meta?.notices?.map((n, k) => <div key={k} className="small muted" style={{ marginTop: 4 }}>※ {n}</div>)}
            {m.meta?.nearest && m.meta.nearest.length > 0 && (
              <div className="small muted" style={{ marginTop: 6 }}>{t("관련도가 낮아 근거로 쓰지 않은 가장 가까운 기록")}:
                {m.meta.nearest.map((x, k) => <Link key={k} to={x.link} className="cite">· {x.label}</Link>)}</div>
            )}
          </div>
        ))}
        {busy && <div className="msg assistant" style={{ width: "70%" }}><Skeleton lines={2} /></div>}
      </div>
      {error && <div className="notice danger" role="alert">{error}</div>}
      <form className="row" onSubmit={submit} style={{ flexWrap: "nowrap" }}>
        <label className="sr-only" htmlFor={`rag-input-${fixedProjectId ?? "all"}`}>{t("질문 입력")}</label>
        <input id={`rag-input-${fixedProjectId ?? "all"}`} className="input" value={text} onChange={(e) => setText(e.target.value)}
          placeholder={t("기록에 대해 질문하세요")} maxLength={4000} />
        <button className="btn primary" disabled={busy || !text.trim()} aria-label={t("질문 보내기")}><Icon name="send" size={16} /></button>
      </form>
    </section>
  );
}
