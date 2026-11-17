import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { api, qs } from "../api";
import PaperCard, { Paper } from "../components/PaperCard";
import RagChat from "../components/RagChat";
import TodayPanel from "../components/TodayPanel";
import { CardSkeleton, Empty, ErrorNote, Icon, JobProgress, PageHead } from "../components/ui";
import { useApi, useJob } from "../hooks";

export default function Home() {
  const { t } = useTranslation();
  const [range, setRange] = useState("30d");
  const papers = useApi<any>(`/papers${qs({ range, limit: 8 })}`);
  const { job, running, track } = useJob(() => papers.reload(true));
  const refresh = async () => track((await api.post("/papers/refresh", { days: range === "7d" ? 7 : 30 })).job_id);

  return (
    <>
      <PageHead title={t("홈")} desc={t("관심 영역의 최신 문헌, 오늘 할 일과 일정, 내 기록 Q&A를 한눈에 봅니다.")} />
      <div className="home-grid">
        <section aria-label={t("최신 문헌")} className="stack">
          <div className="panel-title" style={{ marginBottom: 0 }}>
            <h2>{t("최신 문헌")}{papers.data?.set && <span className="muted" style={{ fontWeight: 400 }}> · {papers.data.set.name}</span>}</h2>
            <div className="row">
              <label className="sr-only" htmlFor="home-range">{t("기간")}</label>
              <select id="home-range" className="select" value={range} onChange={(e) => setRange(e.target.value)}>
                <option value="7d">{t("최근 7일")}</option><option value="30d">{t("최근 30일")}</option>
              </select>
              <button className="btn" onClick={refresh} disabled={running}><Icon name="refresh" size={15} /> {t("새로고침")}</button>
            </div>
          </div>
          <JobProgress job={job} />
          {job?.status === "done" && job.result?.source_errors && Object.keys(job.result.source_errors).length > 0 && (
            <div className="notice warn">{t("일부 소스에 연결하지 못했습니다")}: {Object.keys(job.result.source_errors).join(", ")}</div>
          )}
          {papers.loading ? <CardSkeleton /> : papers.error ? <ErrorNote message={papers.error} onRetry={papers.reload} /> :
            !papers.data.set ? (
              <Empty title={t("관심 연구 영역을 먼저 설정하세요")}><Link to="/interests">{t("관심 연구 영역 설정하기")}</Link></Empty>
            ) : papers.data.items.length === 0 ? (
              <Empty title={t("이 기간에 수집된 문헌이 없습니다")}>{t("‘새로고침’을 눌러 최신 문헌을 수집하거나 기간을 넓혀 보세요.")}</Empty>
            ) : (
              <>
                {papers.data.cold_start && <p className="small muted">{t("피드백 {{n}}건 — 10건이 모이기 전까지는 키워드 중심으로 추천합니다.", { n: papers.data.feedback_count })}</p>}
                {papers.data.items.map((p: Paper) => <PaperCard key={p.id} paper={p} reasonTags={papers.data.reason_tags} />)}
                {papers.data.total > papers.data.items.length && <Link to="/papers" className="btn" style={{ alignSelf: "center" }}>{t("문헌 {{n}}건 모두 보기", { n: papers.data.total })}</Link>}
              </>
            )}
        </section>
        <div className="home-side">
          <TodayPanel />
          <div className="card"><RagChat /></div>
        </div>
      </div>
    </>
  );
}
