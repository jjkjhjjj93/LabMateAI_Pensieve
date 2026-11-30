import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { api, qs } from "../api";
import LitSearchBox from "../components/LitSearchBox";
import HomeOptimizeCard from "../components/optimize/HomeOptimizeCard";
import PaperCard, { Paper } from "../components/PaperCard";
import RagChat from "../components/RagChat";
import ScrollArea from "../components/ScrollArea";
import TodayPanel from "../components/TodayPanel";
import { CardSkeleton, Empty, ErrorNote, Icon, JobProgress, PageHead } from "../components/ui";
import { useApi, useJob } from "../hooks";

export default function Home() {
  const { t } = useTranslation();
  const [range, setRange] = useState("30d");
  const papers = useApi<any>(`/papers${qs({ range, limit: 8 })}`);
  const recent = useApi<any[]>("/papers/searches?limit=3");
  const { job, running, track } = useJob(() => papers.reload(true));
  const refresh = async () => track((await api.post("/papers/refresh", { days: range === "7d" ? 7 : 30 })).job_id);

  return (
    <>
      <PageHead title={t("홈")} desc={t("관심 영역의 최신 문헌, 오늘 할 일과 일정, 내 기록 Q&A를 한눈에 봅니다.")} />
      <section className="card home-search" aria-labelledby="home-search-title">
        <div className="panel-title">
          <h2 id="home-search-title">{t("문헌 검색")}</h2>
          <span className="row small" style={{ gap: 10 }}>
            {recent.data && recent.data.length > 0 && <span className="muted home-recent">{t("최근")}: {recent.data.slice(0, 3).map((h, i) => (
              <span key={h.id}>{i > 0 && ", "}<Link to={`/papers/search?id=${h.id}`}>{h.query.length > 18 ? h.query.slice(0, 18) + "…" : h.query}</Link></span>))}</span>}
            <Link to="/papers/search">{t("직접 검색 열기")}</Link>
          </span>
        </div>
        <LitSearchBox compact />
        <p className="small muted" style={{ margin: "8px 0 0" }}>{t("문헌 소스(OpenAlex 등)와 설정한 AI 모델, 내 선호 프로필을 함께 써서 관련 문헌을 찾아 추천합니다.")}</p>
      </section>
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
                <p className="small muted" style={{ margin: 0 }}>
                  {papers.data.cold_start && <>{t("피드백 {{n}}건 — 10건이 모이기 전까지는 키워드 중심으로 추천합니다.", { n: papers.data.feedback_count })} · </>}
                  {t("목록 위에서 스크롤하면 문헌 목록만, 목록 밖에서 스크롤하면 전체 화면이 움직입니다.")}
                </p>
                <ScrollArea label={t("최신 문헌 목록 (목록 안에서 따로 스크롤)")} className="home-papers stack" deps={[papers.data]}>
                  {papers.data.items.map((p: Paper) => <PaperCard key={p.id} paper={p} reasonTags={papers.data.reason_tags} />)}
                  {papers.data.total > papers.data.items.length && <Link to="/papers" className="btn" style={{ alignSelf: "center" }}>{t("문헌 {{n}}건 모두 보기", { n: papers.data.total })}</Link>}
                </ScrollArea>
              </>
            )}
        </section>
        <div className="home-side">
          <TodayPanel />
          <HomeOptimizeCard />
          <div className="card"><RagChat /></div>
        </div>
      </div>
    </>
  );
}
