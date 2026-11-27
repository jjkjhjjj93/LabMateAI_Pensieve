import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useSearchParams } from "react-router-dom";
import { api } from "../api";
import LitSearchBox, { YEAR_OPTIONS } from "../components/LitSearchBox";
import PaperCard, { Paper } from "../components/PaperCard";
import { CardSkeleton, Empty, ErrorNote, JobProgress, PageHead } from "../components/ui";
import { useApi, useJob } from "../hooks";

const SOURCE_LABEL: Record<string, string> = { openalex: "OpenAlex", arxiv: "arXiv", pubmed: "PubMed", crossref: "Crossref", semanticscholar: "Semantic Scholar" };

export default function PaperSearch() {
  const { t } = useTranslation();
  const [params, setParams] = useSearchParams();
  const id = params.get("id");
  const search = useApi<any>(id ? `/papers/searches/${id}` : null);
  const history = useApi<any[]>("/papers/searches?limit=8");
  const { job, running, track, clear } = useJob(() => { search.reload(true); history.reload(true); });
  const [showLow, setShowLow] = useState(false);

  // 진행 중인 검색을 열면(홈에서 시작한 경우 등) 진행 상황을 따라간다
  useEffect(() => {
    const s = search.data;
    if (s && (s.status === "queued" || s.status === "running") && s.job_id && job?.id !== s.job_id) track(s.job_id);
  }, [search.data, job?.id, track]);
  useEffect(() => { setShowLow(false); if (!id) clear(); }, [id]); // eslint-disable-line react-hooks/exhaustive-deps

  const started = (sid: number, jobId: number) => { setParams({ id: String(sid) }); track(jobId); };
  const remove = async (sid: number) => {
    await api.del(`/papers/searches/${sid}`);
    if (String(sid) === id) setParams({});
    history.reload(true);
  };

  const s = search.data;
  const plan = s?.plan || {};
  const items: Paper[] = s?.items || [];
  const relevant = items.filter((p: any) => p.breakdown.ai === null || p.breakdown.ai > 0);
  const low = items.filter((p: any) => p.breakdown.ai === 0);
  const busy = running || s?.status === "queued" || s?.status === "running";
  const yearLabel = (y: number) => YEAR_OPTIONS.find(([v]) => v === y)?.[1] || `${y}년`;

  return (
    <>
      <PageHead title={t("직접 검색")} desc={t("찾고 싶은 문헌을 직접 입력하면, 설정된 문헌 소스와 AI 모델, 내 선호 프로필을 함께 써서 관련 문헌을 추천합니다.")} />
      <section className="card stack" style={{ marginBottom: 16 }}>
        <LitSearchBox key={id || "new"} initialQuery={s?.query || ""} initialYears={s?.options?.years ?? 5} autoFocus={!id} onStarted={started} />
        {(history.data || []).length > 0 && (
          <div className="row small" style={{ gap: 6 }}>
            <span className="muted">{t("최근 검색")}:</span>
            {history.data!.map((h) => (
              <span key={h.id} className={"chip static lit-history" + (String(h.id) === id ? " on" : "")}>
                <Link to={`/papers/search?id=${h.id}`} title={h.query}>{h.query.length > 28 ? h.query.slice(0, 28) + "…" : h.query}</Link>
                <button type="button" className="lit-history-x" aria-label={`${h.query} ${t("검색 기록 삭제")}`} onClick={() => remove(h.id)}>×</button>
              </span>
            ))}
          </div>
        )}
      </section>

      <div className="stack">
        {busy && <JobProgress job={job ?? { id: 0, status: "running", progress: 0.02, message: t("검색 준비 중…"), result: {} }} />}
        {!id ? (
          <Empty title={t("검색어를 입력해 문헌을 찾아보세요")}>
            {t("한국어 문장도 됩니다. AI 모델이 설정되어 있으면 영어 학술 검색어로 바꿔 찾고, 결과마다 관련도와 근거를 붙입니다.")}
          </Empty>
        ) : search.loading && !s ? <CardSkeleton count={3} /> : search.error ? <ErrorNote message={search.error} onRetry={search.reload} /> : s && (
          <>
            {s.status === "error" && <div className="notice danger" role="alert">{t("검색에 실패했습니다")}: {s.message}</div>}
            {plan.queries && (
              <div className="card lit-plan">
                <div className="row" style={{ gap: 6 }}>
                  <strong>{plan.planner === "llm" ? t("AI 검색 계획") : t("검색 계획")}</strong>
                  {plan.intent && <span className="muted">— {plan.intent}</span>}
                </div>
                <div className="row small" style={{ gap: 6, marginTop: 6 }}>
                  <span className="muted">{t("검색어")}:</span>{plan.queries.map((q: string) => <span key={q} className="tag info">{q}</span>)}
                  {plan.keywords?.length > 0 && <><span className="muted" style={{ marginLeft: 6 }}>{t("핵심어")}:</span>
                    {plan.keywords.slice(0, 8).map((k: any) => <span key={k.term} className="tag neutral">{k.term}{k.term_ko ? ` (${k.term_ko})` : ""}</span>)}</>}
                </div>
                <p className="small muted" style={{ margin: "6px 0 0" }}>
                  {t("기간")} {plan.date_from === "1900-01-01" ? t(yearLabel(0)) : `${plan.date_from} ~ ${plan.date_to}`}
                  {s.status === "done" && <> · {t("후보 {{n}}건 중 상위 {{m}}건", { n: plan.candidates ?? 0, m: items.length })}</>}
                  {plan.model && <> · {t("계획")}: {plan.model}</>}
                  {plan.reranked && <> · {t("AI 관련도 판단")}: {plan.rerank_model}</>}
                </p>
                {plan.notice && <p className="notice warn" style={{ marginTop: 8 }}>{t(plan.notice)} <Link to="/settings">{t("설정 → LLM")}</Link></p>}
                {plan.source_errors && Object.keys(plan.source_errors).length > 0 &&
                  <p className="small muted" style={{ margin: "6px 0 0" }}>※ {t("연결하지 못한 소스")}: {Object.keys(plan.source_errors).map((k) => SOURCE_LABEL[k] || k).join(", ")}</p>}
              </div>
            )}
            {s.status === "done" && (items.length === 0 ? (
              <Empty title={t("검색 결과가 없습니다")}>{t("검색어를 바꾸거나 기간을 넓혀 보세요.")}</Empty>
            ) : (
              <>
                <p className="small muted" style={{ margin: 0 }}>{t("관련도순 · 좋아요/관심없음은 ‘문헌 추천’과 같은 선호 프로필에 반영됩니다. 검색 결과는 추천 목록에는 추가되지 않습니다.")}</p>
                {relevant.map((p) => <PaperCard key={p.id} paper={p} reasonTags={s.reason_tags} detailed reasonLabel={t("이 문헌을 찾은 이유")} />)}
                {low.length > 0 && (showLow
                  ? low.map((p) => <PaperCard key={p.id} paper={p} reasonTags={s.reason_tags} detailed reasonLabel={t("이 문헌을 찾은 이유")} />)
                  : <button className="btn" style={{ alignSelf: "center" }} onClick={() => setShowLow(true)}>{t("AI가 관련 낮음으로 판단한 문헌 {{n}}건 보기", { n: low.length })}</button>)}
              </>
            ))}
          </>
        )}
      </div>
    </>
  );
}
