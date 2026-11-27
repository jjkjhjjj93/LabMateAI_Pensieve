import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { api } from "../api";
import { Icon } from "./ui";

export type Paper = {
  id: number; title: string; authors: string[]; journal: string; published_date: string | null; doi: string | null;
  url: string; oa_pdf_url: string; sources: string[]; is_demo: boolean; has_abstract: boolean; summary: string | null;
  summary_model: string | null; score: number; breakdown: Record<string, number | null>; cold_start: boolean; reason: string;
  feedback: { verdict: "like" | "dislike"; reason_tags: string[] } | null;
};

/** 피드백은 카드 안에서 바로 반영한다. 목록 순위는 다음 새로고침 때 갱신된다(누르는 도중 카드가 움직이지 않게). */
export default function PaperCard({ paper, reasonTags, detailed = false, reasonLabel }: {
  paper: Paper; reasonTags: Record<string, string>; detailed?: boolean; reasonLabel?: string;
}) {
  const { t } = useTranslation();
  const [picking, setPicking] = useState(false);
  const [tags, setTags] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [summary, setSummary] = useState(paper.summary);
  const [feedback, setFeedback] = useState(paper.feedback);
  const fb = feedback?.verdict;

  const send = async (fn: () => Promise<unknown>) => {
    setBusy(true); setNote(null);
    try { await fn(); } catch (e: any) { setNote(e.message); } finally { setBusy(false); }
  };
  const clear = () => send(async () => { await api.del(`/papers/${paper.id}/feedback`); setFeedback(null); });
  const like = () => fb === "like" ? clear() : send(async () => {
    await api.post(`/papers/${paper.id}/feedback`, { verdict: "like" }); setFeedback({ verdict: "like", reason_tags: [] }); setPicking(false);
  });
  const dislike = () => send(async () => {
    await api.post(`/papers/${paper.id}/feedback`, { verdict: "dislike", reason_tags: tags });
    setFeedback({ verdict: "dislike", reason_tags: tags }); setPicking(false);
  });
  const summarize = async () => {
    setBusy(true); setNote(null);
    try {
      const r = await api.post(`/papers/${paper.id}/summarize`);
      if (r.status === "ok") setSummary(r.summary);
      else setNote(r.status === "no_llm" ? t("LLM이 설정되지 않아 요약할 수 없습니다. 설정에서 API 키를 입력하거나 로컬 모델을 실행하세요.") : (r.message || t("요약에 실패했습니다.")));
    } catch (e: any) { setNote(e.message); } finally { setBusy(false); }
  };
  const authors = paper.authors.slice(0, detailed ? 6 : 3).join(", ") + (paper.authors.length > (detailed ? 6 : 3) ? " 외" : "");

  return (
    <article className="card paper-card" aria-labelledby={`paper-${paper.id}`}>
      <h3 id={`paper-${paper.id}`}>{paper.title}</h3>
      <div className="meta">
        {authors && <>{authors} · </>}{paper.journal || t("저널 정보 없음")} · {paper.published_date || t("날짜 미상")} ·{" "}
        <a href={paper.url} target="_blank" rel="noopener noreferrer">{paper.doi ? `DOI ${paper.doi}` : t("원문")} <Icon name="external" size={12} /></a>
        {paper.is_demo && <> · <span className="tag neutral">{t("데모 데이터")}</span></>}
      </div>
      {!paper.has_abstract ? (
        <p className="muted"><span className="tag neutral">{t("초록 없음")}</span> {t("초록이 제공되지 않아 요약하지 않았습니다.")}</p>
      ) : summary ? (
        <>
          <p className="summary">{summary}</p>
          <p className="small muted">{t("초록 기반 요약")}{paper.summary_model === "demo" ? ` · ${t("데모용 예시 요약")}` : ""}</p>
        </>
      ) : (
        <div className="row"><span className="muted">{t("아직 요약하지 않았습니다.")}</span>
          <button className="btn sm" onClick={summarize} disabled={busy}>{t("요약 생성")}</button></div>
      )}
      <div className="reason"><strong>{reasonLabel || t("이 논문이 추천된 이유")}</strong> — {paper.reason}
        {detailed && (
          <div className="small muted" style={{ marginTop: 4 }}>
            {"relevance" in paper.breakdown
              ? <>{t("점수")} {paper.score.toFixed(2)} · {t("검색 관련도")} {paper.breakdown.relevance} · {t("AI 판단")} {paper.breakdown.ai ?? "—"} · {t("내 선호")} {paper.breakdown.personal}</>
              : <>{t("점수")} {paper.score.toFixed(2)} · {t("키워드")} {paper.breakdown.keyword} · {t("유사도")} {paper.breakdown.embedding} · {t("프로필")} {paper.breakdown.profile} · {t("패널티")} {paper.breakdown.dislike_penalty}</>}
          </div>
        )}
      </div>
      <div className="row">
        <button className={"btn sm" + (fb === "like" ? " on" : "")} onClick={like} disabled={busy} aria-pressed={fb === "like"}>
          <Icon name="thumbUp" size={14} /> {t("좋아요")}
        </button>
        <button className={"btn sm" + (fb === "dislike" ? " on" : "")} aria-pressed={fb === "dislike"} aria-expanded={picking} disabled={busy}
          onClick={() => { if (fb === "dislike") clear(); else { setTags([]); setPicking(!picking); } }}>
          <Icon name="x" size={14} /> {t("관심없음")}
        </button>
        {fb === "dislike" && feedback!.reason_tags.map((r) => <span className="tag neutral" key={r}>{reasonTags[r] || r}</span>)}
        {detailed && paper.oa_pdf_url && <Link className="btn sm ghost" to={`/papers/extraction?paper=${paper.id}`}>{t("Figure · 데이터 추출")}</Link>}
      </div>
      {picking && (
        <fieldset style={{ border: 0, padding: 0, margin: "10px 0 0" }}>
          <legend className="small muted">{t("관심없는 이유를 선택하세요 (하나 이상)")}</legend>
          <div className="row" style={{ marginTop: 6 }}>
            {Object.entries(reasonTags).map(([k, label]) => (
              <button key={k} type="button" className={"chip" + (tags.includes(k) ? " on" : "")} aria-pressed={tags.includes(k)}
                onClick={() => setTags(tags.includes(k) ? tags.filter((x) => x !== k) : [...tags, k])}>{label}</button>
            ))}
            <button className="btn sm primary" disabled={!tags.length || busy} onClick={dislike}>{t("확인")}</button>
            <button className="btn sm ghost" onClick={() => setPicking(false)}>{t("취소")}</button>
          </div>
        </fieldset>
      )}
      {note && <p className="notice warn" style={{ marginTop: 8 }} role="alert">{note}</p>}
    </article>
  );
}
