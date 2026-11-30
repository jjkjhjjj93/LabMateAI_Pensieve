import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { api } from "../../api";
import { CardSkeleton, Empty, ErrorNote, PageHead } from "../../components/ui";
import { useApi } from "../../hooks";
import { CAMP_STATUS_KO, pv } from "./OptimizeCampaign";

export function CampaignCard({ s, compact = false }: { s: any; compact?: boolean }) {
  const { t } = useTranslation();
  const pct = Math.min(100, (100 * s.completed) / (s.total_runs || 1));
  return (
    <article className={"card stack opt-camp" + (compact ? " compact" : "")} style={{ gap: 8 }}>
      <div className="row" style={{ justifyContent: "space-between" }}>
        <Link to={`/optimize/${s.id}`} className="opt-camp-title">{s.name}</Link>
        <span className="row" style={{ gap: 4 }}>
          {s.is_demo && <span className="tag neutral">{t("데모")}</span>}
          <span className="tag neutral">{s.has_prior ? t("이전 데이터 있음") : t("새로 시작")}</span>
          <span className={"tag " + (s.status === "running" ? "info" : "")}>{t(CAMP_STATUS_KO[s.status] || s.status)}</span>
        </span>
      </div>
      <div className="small muted">{t("변수")}: {s.parameters.join(", ")} · {t("목표")}: {s.objectives.map((o: any) => `${o.name} ${o.direction === "maximize" ? "↑" : "↓"}`).join(", ")}</div>
      <div className="row small" style={{ gap: 10 }}>
        <span>{t("완료")} <strong>{s.completed}</strong>/{s.total_runs}</span>
        <div className="opt-progress grow" role="progressbar" aria-label={t("진행률")} aria-valuemin={0} aria-valuemax={s.total_runs} aria-valuenow={s.completed}><div style={{ width: `${pct}%` }} /></div>
        <span>{t("라운드")} {s.rounds}</span>
      </div>
      <div className="row small" style={{ gap: 10 }}>
        {s.best ? <span>{t("현재 최고")} {s.best.outcome} <strong>{pv(s.best.value)}</strong> {s.best.unit} <span className="muted">(#{s.best.run_seq})</span></span> : <span className="muted">{t("아직 완료된 결과가 없습니다")}</span>}
        {s.pending_review > 0 && <span className="tag info">{t("검토 대기 {{n}}", { n: s.pending_review })}</span>}
        {s.in_progress > 0 && <span className="tag warn">{t("진행 중 {{n}}", { n: s.in_progress })}</span>}
      </div>
    </article>
  );
}

export default function OptimizeList() {
  const { t } = useTranslation();
  const list = useApi<any[]>("/optimize/campaigns");
  return (
    <>
      <PageHead title={t("실험 최적화")} desc={t("LHS 초기 설계와 베이지안 최적화(BO)로 적은 실험 횟수 안에 최적 조건을 찾습니다. 변수·결과값·제약·예산만 정하면 같은 규칙으로 진행합니다.")}>
        <Link className="btn primary" to="/optimize/new">+ {t("새 캠페인")}</Link>
      </PageHead>
      <section className="card opt-flow" aria-label={t("진행 흐름")}>
        {["이전 데이터 불러오기(선택)", "설정·검증", "초기 설계(LHS)", "실험 · 결과 입력", "모델 학습 · 다음 실험 제안", "연구자 검토 · 종료 판단", "결과 해석 · 확인 실험"].map((s, i) => (
          <span key={s} className={i >= 3 && i <= 5 ? "loop" : ""}><b>{i}</b>{t(s)}</span>))}
        <span className="small muted">{t("3–5단계를 종료 조건을 만족할 때까지 반복합니다.")}</span>
      </section>
      {list.loading ? <CardSkeleton count={2} /> : list.error ? <ErrorNote message={list.error} onRetry={list.reload} /> :
        list.data!.length === 0 ? <Empty title={t("아직 캠페인이 없습니다")}><Link to="/optimize/new">{t("새 캠페인 만들기")}</Link></Empty> : (
          <div className="opt-list">{list.data!.map((s) => (
            <div key={s.id} className="stack" style={{ gap: 4 }}>
              <CampaignCard s={s} />
              <button className="btn sm ghost" style={{ alignSelf: "flex-end" }} onClick={async () => {
                if (!window.confirm(t("‘{{n}}’ 캠페인과 모든 실험 기록을 삭제할까요? 되돌릴 수 없습니다.", { n: s.name }))) return;
                await api.del(`/optimize/campaigns/${s.id}`); list.reload(true);
              }}>{t("삭제")}</button>
            </div>))}</div>
        )}
    </>
  );
}
