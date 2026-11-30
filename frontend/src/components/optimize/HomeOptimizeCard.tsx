import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { useApi } from "../../hooks";
import { CAMP_STATUS_KO, pv, SOURCE_KO, STATUS_KO } from "../../pages/optimize/OptimizeCampaign";
import { Skeleton } from "../ui";

/** 홈: 가장 최근에 다룬 실험 설계(캠페인) 요약과 다음 할 일. */
export default function HomeOptimizeCard() {
  const { t } = useTranslation();
  const d = useApi<any>("/optimize/latest");
  const s = d.data?.campaign;
  return (
    <section className="card stack home-opt" aria-labelledby="home-opt-title" style={{ gap: 8 }}>
      <div className="panel-title" style={{ marginBottom: 0 }}>
        <h2 id="home-opt-title">{t("최근 실험 설계")}</h2>
        <Link to="/optimize" className="small">{d.data?.total > 1 ? t("전체 {{n}}개 보기", { n: d.data.total }) : t("실험 최적화")}</Link>
      </div>
      {d.loading ? <Skeleton lines={3} /> : !s ? (
        <p className="small muted" style={{ margin: 0 }}>{t("아직 캠페인이 없습니다.")} <Link to="/optimize/new">{t("새 캠페인 만들기")}</Link></p>
      ) : (
        <>
          <div className="row" style={{ justifyContent: "space-between" }}>
            <Link to={`/optimize/${s.id}`} className="opt-camp-title">{s.name}</Link>
            <span className={"tag " + (s.status === "running" ? "info" : "")}>{t(CAMP_STATUS_KO[s.status] || s.status)}</span>
          </div>
          <div className="row small" style={{ gap: 10 }}>
            <span>{t("완료")} <strong>{s.completed}</strong>/{s.total_runs}</span>
            <div className="opt-progress grow" role="progressbar" aria-label={t("진행률")} aria-valuemin={0} aria-valuemax={s.total_runs} aria-valuenow={s.completed}><div style={{ width: `${Math.min(100, (100 * s.completed) / (s.total_runs || 1))}%` }} /></div>
            <span className="muted">{t("라운드")} {s.rounds}</span>
          </div>
          {s.best && <div className="small">{t("현재 최고")} {s.best.outcome} <strong>{pv(s.best.value)}</strong> {s.best.unit} · <span className="muted">{Object.entries(s.best.params).map(([k, v]) => `${k} ${pv(v)}`).join(", ")}</span></div>}
          {d.data.next?.length > 0 ? (
            <div className="small">
              <div className="muted" style={{ marginBottom: 2 }}>{s.pending_review > 0 ? t("검토 대기 중인 제안") : t("진행할 실험")}</div>
              <ul className="home-opt-next">{d.data.next.map((r: any) => (
                <li key={r.id}><span className="tag neutral">#{r.seq} {t(STATUS_KO[r.status])}</span> {Object.entries(r.params_set).map(([k, v]) => `${k} ${pv(v)}`).join(", ")}
                  {r.source !== "bo" && <span className="muted"> · {t(SOURCE_KO[r.source] || r.source)}</span>}</li>))}</ul>
            </div>
          ) : <p className="small muted" style={{ margin: 0 }}>{t("진행 중인 실험이 없습니다. 캠페인에서 다음 실험 제안을 받아 보세요.")}</p>}
          <div className="row"><Link className="btn sm primary" to={`/optimize/${s.id}?tab=${s.pending_review > 0 ? "suggest" : s.in_progress > 0 ? "runs" : "analysis"}`}>
            {s.pending_review > 0 ? t("제안 검토하기") : s.in_progress > 0 ? t("결과 입력하기") : t("분석 보기")}</Link></div>
        </>
      )}
    </section>
  );
}
