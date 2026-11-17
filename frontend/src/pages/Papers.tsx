import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { api, qs, todayStr } from "../api";
import PaperCard, { Paper } from "../components/PaperCard";
import { CardSkeleton, Empty, ErrorNote, Icon, JobProgress, PageHead } from "../components/ui";
import { useApi, useJob } from "../hooks";

export default function Papers() {
  const { t } = useTranslation();
  const sets = useApi<any[]>("/interest-sets");
  const [setId, setSetId] = useState<number | "">("");
  const [range, setRange] = useState("30d");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState(todayStr());
  const [fbFilter, setFbFilter] = useState("all");
  const papers = useApi<any>(`/papers${qs({ range, date_from: range === "custom" ? from : "", date_to: range === "custom" ? to : "", set_id: setId, limit: 200 })}`);
  const { job, running, track } = useJob(() => papers.reload(true));
  const refresh = async () => {
    const days = range === "7d" ? 7 : range === "custom" && from ? Math.max(1, Math.ceil((Date.now() - new Date(from).getTime()) / 86400000)) : 30;
    track((await api.post("/papers/refresh", { set_id: setId || null, days: Math.min(days, 365) })).job_id);
  };
  const items: Paper[] = (papers.data?.items || []).filter((p: Paper) =>
    fbFilter === "all" ? true : fbFilter === "unrated" ? !p.feedback : p.feedback?.verdict === fbFilter);

  return (
    <>
      <PageHead title={t("문헌 추천")} desc={t("관심 영역 키워드로 수집한 문헌을 추천 점수순으로 보여줍니다. 수집은 하루 한 번 자동으로 실행됩니다.")}>
        <button className="btn" onClick={() => papers.reload()}>{t("순위 다시 계산")}</button>
        <button className="btn primary" onClick={refresh} disabled={running}><Icon name="refresh" size={15} /> {t("지금 수집")}</button>
      </PageHead>
      <div className="card row" style={{ marginBottom: 16 }}>
        <label className="field"><span>{t("관심 영역 세트")}</span>
          <select className="select" value={setId} onChange={(e) => setSetId(e.target.value ? Number(e.target.value) : "")}>
            <option value="">{t("활성 세트")}</option>
            {(sets.data || []).map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
          </select></label>
        <label className="field"><span>{t("기간")}</span>
          <select className="select" value={range} onChange={(e) => setRange(e.target.value)}>
            <option value="7d">{t("최근 7일")}</option><option value="30d">{t("최근 30일")}</option>
            <option value="custom">{t("사용자 지정")}</option><option value="all">{t("전체")}</option>
          </select></label>
        {range === "custom" && (<>
          <label className="field"><span>{t("시작일")}</span><input type="date" className="input" value={from} max={to} onChange={(e) => setFrom(e.target.value)} /></label>
          <label className="field"><span>{t("종료일")}</span><input type="date" className="input" value={to} onChange={(e) => setTo(e.target.value)} /></label>
        </>)}
        <label className="field"><span>{t("피드백")}</span>
          <select className="select" value={fbFilter} onChange={(e) => setFbFilter(e.target.value)}>
            <option value="all">{t("전체")}</option><option value="unrated">{t("미평가")}</option>
            <option value="like">{t("좋아요")}</option><option value="dislike">{t("관심없음")}</option>
          </select></label>
        <span className="grow" />
        {papers.data && <span className="small muted">{t("{{n}}건", { n: items.length })} · {t("피드백은 다음 새로고침 때 순위에 반영")} · {papers.data.cold_start ? t("콜드 스타트(키워드 우선)") : t("피드백 반영 추천")} · {t("피드백 {{n}}건", { n: papers.data.feedback_count })}</span>}
      </div>
      <div className="stack">
        <JobProgress job={job} />
        {job?.status === "done" && (
          <div className="notice">{t("수집 완료")}: {job.result.collected ?? 0}{t("건")}{job.result.message ? ` — ${job.result.message}` : ""}
            {job.result.source_errors && Object.keys(job.result.source_errors).length > 0 && ` · ${t("연결 실패 소스")}: ${Object.keys(job.result.source_errors).join(", ")}`}</div>
        )}
        {papers.loading ? <CardSkeleton count={4} /> : papers.error ? <ErrorNote message={papers.error} onRetry={papers.reload} /> :
          !papers.data.set ? <Empty title={t("관심 연구 영역을 먼저 설정하세요")}><Link to="/interests">{t("관심 연구 영역 설정하기")}</Link></Empty> :
            items.length === 0 ? <Empty title={t("조건에 맞는 문헌이 없습니다")}>{t("‘지금 수집’을 누르거나 기간·필터를 바꿔 보세요.")}</Empty> :
              items.map((p) => <PaperCard key={p.id} paper={p} reasonTags={papers.data.reason_tags} detailed />)}
      </div>
    </>
  );
}
