import { FormEvent, useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { api, qs } from "../../api";
import { ConvergenceChart, fmt, Heatmap, ImportanceBars, PDChart, ScatterChart, SPoint } from "../../components/charts/OptCharts";
import ConfigEditor, { EState, fromConfig, toConfig, useValidation, ValidationBox } from "../../components/optimize/ConfigEditor";
import { Empty, ErrorNote, JobProgress, Modal, PageHead, Skeleton, Toast } from "../../components/ui";
import { useApi, useJob, useToast } from "../../hooks";

export const STATUS_KO: Record<string, string> = { proposed: "제안됨", approved: "승인", running: "실행 중", completed: "완료", failed: "실패", rejected: "거절", excluded: "제외" };
export const SOURCE_KO: Record<string, string> = { imported: "불러옴", initial: "초기 설계", bo: "BO 제안", manual: "수동", replicate: "반복점", reference: "기준점", confirm: "확인 실험" };
export const CAMP_STATUS_KO: Record<string, string> = { setup: "설정 중", initial: "초기 설계 진행", running: "최적화 진행", confirming: "확인 실험", done: "완료" };
const STATUS_TAG: Record<string, string> = { proposed: "info", approved: "", running: "warn", completed: "ok", failed: "warn", rejected: "neutral", excluded: "neutral" };
type Tab = "analysis" | "design" | "runs" | "suggest" | "config" | "history";
const TABS: [Tab, string][] = [["analysis", "분석 대시보드"], ["design", "초기 설계"], ["runs", "실험 기록 · 결과 입력"], ["suggest", "다음 실험 제안"], ["config", "설정"], ["history", "이력 · 내보내기"]];

export const pv = (v: any) => (v === null || v === undefined || v === "" ? "—" : typeof v === "number" ? fmt(v, 4) : String(v));

export default function OptimizeCampaign() {
  const { t } = useTranslation();
  const { id } = useParams();
  const [params, setParams] = useSearchParams();
  const tab = (params.get("tab") as Tab) || "analysis";
  const camp = useApi<any>(`/optimize/campaigns/${id}`);
  const toast = useToast();
  const c = camp.data;
  const setTab = (k: Tab) => setParams({ tab: k }, { replace: true });

  if (camp.loading && !c) return <Skeleton lines={8} />;
  if (camp.error) return <ErrorNote message={camp.error} onRetry={camp.reload} />;
  if (!c) return null;
  const counts = c.counts || {};
  const hasInitial = c.runs.some((r: any) => r.batch === 1);
  const nextStep = !hasInitial && !c.has_prior ? "design" : (counts.approved || 0) + (counts.running || 0) > 0 ? "runs" : (counts.proposed || 0) > 0 ? "suggest" : "suggest";
  const hint: Record<string, string> = { design: "다음 단계: 초기 실험 설계를 만드세요.", runs: "다음 단계: 승인된 실험을 진행하고 결과를 입력하세요.", suggest: "다음 단계: 다음 실험 제안을 받거나 제안을 검토하세요." };

  return (
    <>
      <PageHead title={c.name} desc={c.description || t("실험 최적화 캠페인")}>
        <Link className="btn" to="/optimize">{t("목록으로")}</Link>
      </PageHead>
      <div className="opt-head card row">
        <span className={"tag " + (c.status === "running" ? "info" : c.status === "done" ? "ok" : "")}>{t(CAMP_STATUS_KO[c.status] || c.status)}</span>
        {c.is_demo && <span className="tag neutral">{t("데모 데이터")}</span>}
        <span>{t("완료")} <strong>{c.completed}</strong> / {c.total_runs}{t("회")}</span>
        <div className="opt-progress" role="progressbar" aria-valuemin={0} aria-valuemax={c.total_runs} aria-valuenow={c.completed}><div style={{ width: `${Math.min(100, (100 * c.completed) / (c.total_runs || 1))}%` }} /></div>
        {c.best && <span>{t("최고")} {c.best.outcome} <strong>{pv(c.best.value)}</strong> {c.best.unit} <span className="muted small">(#{c.best.run_seq})</span></span>}
        {counts.proposed > 0 && <span className="tag info">{t("검토 대기 {{n}}", { n: counts.proposed })}</span>}
        {(counts.approved || 0) + (counts.running || 0) > 0 && <span className="tag warn">{t("진행 중 {{n}}", { n: (counts.approved || 0) + (counts.running || 0) })}</span>}
        <span className="grow" />
        <span className="small muted">{t(hint[nextStep])}</span>
      </div>
      <div className="opt-tabs" role="tablist" aria-label={t("캠페인 화면")}>
        {TABS.map(([k, l]) => <button key={k} role="tab" aria-selected={tab === k} className={"opt-tab" + (tab === k ? " on" : "") + (k === nextStep && tab !== k ? " next" : "")} onClick={() => setTab(k)}>{t(l)}</button>)}
      </div>
      <div role="tabpanel">
        {tab === "analysis" && <AnalysisTab c={c} />}
        {tab === "design" && <DesignTab c={c} reload={camp.reload} toast={toast.show} />}
        {tab === "runs" && <RunsTab c={c} reload={camp.reload} toast={toast.show} />}
        {tab === "suggest" && <SuggestTab c={c} reload={camp.reload} toast={toast.show} goRuns={() => setTab("runs")} />}
        {tab === "config" && <ConfigTab c={c} reload={camp.reload} toast={toast.show} />}
        {tab === "history" && <HistoryTab c={c} />}
      </div>
      <Toast msg={toast.msg} />
    </>
  );
}

// ---------------- 분석 ----------------
function AnalysisTab({ c }: { c: any }) {
  const { t } = useTranslation();
  const an = useApi<any>(`/optimize/campaigns/${c.id}/analysis`, [c.runs.length, c.completed, c.config_version]);
  const [cmode, setCmode] = useState<"mean" | "sd">("mean");
  if (an.loading && !an.data) return <Skeleton lines={8} />;
  if (an.error) return <ErrorNote message={an.error} onRetry={an.reload} />;
  const a = an.data;
  const obj = c.config.outcomes.find((o: any) => o.role === "objective");
  const ylab = `${obj?.name || ""}${obj?.unit ? ` (${obj.unit})` : ""}`;
  if (!a.n_completed) return <Empty title={t("완료된 실험이 아직 없습니다")}>{t("초기 설계 실험의 결과를 입력하면 수렴 그래프와 모델 분석이 나타납니다.")}</Empty>;
  const multi = (a.objectives || []).length > 1;
  return (
    <div className="stack" style={{ gap: 16 }}>
      <div className="opt-cards">
        <section className="card stack" style={{ gap: 6 }}>
          <h3>{multi ? t("Pareto 집합(실측)") : t("최적 조건 — 실측 기준")}</h3>
          {multi ? <p className="small" style={{ margin: 0 }}>{t("지배되지 않는 실험 {{n}}개", { n: a.pareto?.length || 0 })} · {t("기준점")} {Object.entries(a.reference_point || {}).map(([k, v]) => `${k} ${fmt(v as number)}`).join(", ")}</p>
            : a.best_measured ? <>
              <div className="opt-big">{pv(a.best_measured.value)}<span className="small muted"> {obj?.unit} · #{a.best_measured.seq}</span></div>
              <ParamList p={a.best_measured.params} />
            </> : <p className="muted small">{t("제약을 만족한 완료 실험이 없습니다.")}</p>}
        </section>
        {a.best_predicted && <section className="card stack" style={{ gap: 6 }}>
          <h3>{t("최적 조건 — 모델 예측 기준")}</h3>
          <div className="opt-big">{pv(a.best_predicted.mean)}<span className="small muted"> ± {fmt(a.best_predicted.sd)} {obj?.unit}</span></div>
          <p className="small muted" style={{ margin: 0 }}>{t("95 % 예측구간")} {fmt(a.best_predicted.pi95[0])} ~ {fmt(a.best_predicted.pi95[1])}</p>
          <ParamList p={a.best_predicted.params} />
        </section>}
        <section className="card stack" style={{ gap: 6 }}>
          <h3>{t("종료 판단")} {a.stop.recommend_stop ? <span className="tag ok">{t("종료 권장")}</span> : <span className="tag neutral">{t("계속 진행")}</span>}</h3>
          <ul className="opt-checks">
            {a.stop.checks.map((ch: any) => <li key={ch.name} className={ch.met ? "met" : ""}><span aria-hidden="true">{ch.met ? "●" : "○"}</span> <strong>{t(ch.name)}</strong> <span className="small muted">{ch.detail}</span></li>)}
          </ul>
          <p className="small muted" style={{ margin: 0 }}>{t("실제 종료는 연구자가 결정합니다. 종료 전 추천 조건에서 3회 이상 확인 실험을 하세요(실험 기록 → 수동 추가 → 확인 실험).")}</p>
        </section>
      </div>

      <section className="card stack">
        <h3>{t("수렴 그래프")}</h3>
        <ConvergenceChart data={a.convergence} yLabel={multi ? "hypervolume" : ylab} metric={a.metric} />
      </section>

      {multi && a.pareto && <ParetoCard c={c} a={a} />}

      {a.importance && <section className="card stack">
        <h3>{t("변수 중요도")} <span className="small muted">{t("ARD 길이척도 기반(빠른 버전) — 길이척도가 범위보다 훨씬 크면 영향이 작은 변수")}</span></h3>
        <div className="opt-cards">
          {Object.entries(a.importance).map(([k, v]) => (
            <div key={k}><div className="small" style={{ fontWeight: 600, marginBottom: 6 }}>{k}</div><ImportanceBars imp={v as any} low={a.models[k]?.low_impact} /></div>
          ))}
        </div>
      </section>}

      {a.partial_dependence && <section className="card stack">
        <h3>{t("부분 의존도")} <span className="small muted">{t("다른 변수를 모델 최적 조건에 고정하고 한 변수만 바꿀 때 · 띠 = 95 % 구간 · 점선 = 최적값 · 초록 영역 = 운전 권장 범위(최고 예측의 95 % 이상, 제약 만족)")}</span></h3>
        <div className="opt-pd-grid">
          {a.partial_dependence.map((pd: any) => (
            <div key={pd.name}>
              <PDChart pd={pd} yLabel={obj?.name || ""} />
              <p className="small muted" style={{ margin: 0 }}>{t("운전 권장 범위")}: {pd.window?.length ? (pd.type === "continuous" || pd.type === "integer" ? `${pv(pd.window[0])} ~ ${pv(pd.window[1])} ${pd.unit}` : pd.window.join(", ")) : t("없음")}</p>
            </div>
          ))}
        </div>
      </section>}

      {a.contour && <section className="card stack">
        <div className="panel-title" style={{ marginBottom: 0 }}><h3>{t("2D 등고선")} <span className="small muted">{t("중요 변수 2개, 나머지는 최적 조건에 고정")}</span></h3>
          <div className="row" role="group" aria-label={t("표시 값")}>
            <button className={"btn sm" + (cmode === "mean" ? " on" : "")} aria-pressed={cmode === "mean"} onClick={() => setCmode("mean")}>{t("예측 평균")}</button>
            <button className={"btn sm" + (cmode === "sd" ? " on" : "")} aria-pressed={cmode === "sd"} onClick={() => setCmode("sd")}>{t("불확실성")}</button></div></div>
        <Heatmap c={a.contour} mode={cmode} zLabel={obj?.name || ""} />
      </section>}

      <section className="card stack">
        <h3>{t("모델 진단")} <span className="small muted">{t("leave-one-out 교차검증: 각 실험을 빼고 학습한 모델이 그 실험을 얼마나 맞히는지")}</span></h3>
        <div className="opt-cards">
          {Object.entries(a.models).map(([k, m]: [string, any]) => m.status !== "ok" ? (
            <div key={k}><strong>{k}</strong><p className="small muted">{t(m.status)} (n={m.n})</p></div>
          ) : (
            <div key={k} className="stack" style={{ gap: 4 }}>
              <div className="row small"><strong>{k}</strong><span>R² {fmt(m.cv.r2)}</span><span>RMSE {fmt(m.cv.rmse)}</span><span>{t("95 % 구간 포함률")} {Math.round(m.cv.coverage * 100)} %</span>
                {m.warning && <span className="tag warn">⚠ {t(m.warning)}</span>}</div>
              <ScatterChart height={220} diagonal xLabel={t("실측(내부 단위)")} yLabel={t("예측(내부 단위)")}
                groups={{ p: { color: "var(--chart-series-1)", label: t("실험") } }}
                points={m.loo.y.map((y: number, i: number) => ({ x: y, y: m.loo.pred[i], ey: 1.96 * m.loo.sd[i], label: `#${m.loo.seq[i]}`, group: "p" }))} />
            </div>
          ))}
        </div>
        <p className="small muted" style={{ margin: 0 }}>{t("R² < 0 이거나 예측구간이 실측을 자주 담지 못하면, 다음 제안은 자동으로 탐색 비중을 높입니다. 변환과 변수 범위도 다시 확인하세요.")}</p>
      </section>

      {a.drift && <section className="card stack">
        <h3>{t("기준점 drift")} {a.drift.warn ? <span className="tag warn">⚠ {t("추세 있음")}</span> : <span className="tag ok">{t("안정")}</span>}</h3>
        <p className="small" style={{ margin: 0 }}>{t(a.drift.message)}</p>
        <p className="small muted" style={{ margin: 0 }}>{a.drift.values.map((v: any) => `#${v.seq}: ${fmt(v.value, 4)}`).join(" · ")}</p>
      </section>}

      {a.confirmation?.length > 0 && <section className="card stack">
        <h3>{t("확인 실험")}</h3>
        {a.confirmation.map((cf: any, i: number) => (
          <div key={i} className="small"><ParamList p={cf.params} /> {t("{{n}}회 반복", { n: cf.n })} — {Object.entries(cf.results).map(([k, r]: [string, any]) => (
            <span key={k}>{k}: {t("평균")} {fmt(r.mean, 4)} · {t("95 % 예측구간")} {fmt(r.pi95[0])}~{fmt(r.pi95[1])} <span className={"tag " + (r.inside ? "ok" : "warn")}>{r.inside ? t("예측과 일치") : t("구간 밖")}</span> {t(r.advice)}</span>))}</div>
        ))}
      </section>}
    </div>
  );
}

function ParetoCard({ c, a }: { c: any; a: any }) {
  const { t } = useTranslation();
  const objs = c.config.outcomes.filter((o: any) => o.role === "objective");
  if (objs.length < 2) return null;
  const [o1, o2] = objs;
  const ps = new Set((a.pareto || []).map((p: any) => p.run_id));
  const pts: SPoint[] = c.runs.filter((r: any) => r.status === "completed" && r.outcomes[o1.name] != null && r.outcomes[o2.name] != null)
    .map((r: any) => ({ x: r.outcomes[o1.name], y: r.outcomes[o2.name], label: `#${r.seq}`, group: ps.has(r.id) ? "p" : "o" }));
  return (
    <section className="card stack">
      <h3>{t("Pareto front")} <span className="small muted">{o1.name}({t(o1.direction === "maximize" ? "최대화" : "최소화")}) · {o2.name}({t(o2.direction === "maximize" ? "최대화" : "최소화")})</span></h3>
      <ScatterChart xLabel={o1.name} yLabel={o2.name} connect="p" points={pts}
        groups={{ p: { color: "var(--chart-series-1)", label: t("Pareto 집합") }, o: { color: "var(--chart-axis)", label: t("그 외 실험") } }} />
    </section>
  );
}

function ParamList({ p }: { p: Record<string, any> }) {
  return <div className="opt-params">{Object.entries(p || {}).map(([k, v]) => <span key={k}><span className="muted">{k}</span> {pv(v)}</span>)}</div>;
}

// ---------------- 초기 설계 ----------------
function DesignTab({ c, reload, toast }: { c: any; reload: () => void; toast: (m: string) => void }) {
  const { t } = useTranslation();
  const [plan, setPlan] = useState<any>(null);
  const [seed, setSeed] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const created = c.runs.filter((r: any) => r.batch === 1);
  const prior = c.runs.filter((r: any) => r.source === "imported" && r.status === "completed");
  const preview = async () => {
    setBusy(true); setErr(null);
    try { setPlan(await api.post(`/optimize/campaigns/${c.id}/initial-design`, { preview: true, seed: seed ? Number(seed) : null })); }
    catch (e: any) { setErr(e.message); } finally { setBusy(false); }
  };
  const confirm = async (force = false) => {
    setBusy(true); setErr(null);
    try { await api.post(`/optimize/campaigns/${c.id}/initial-design`, { preview: false, seed: plan?.seed ?? null, force }); toast(t("초기 설계를 실험 시트에 추가했습니다.")); setPlan(null); reload(); }
    catch (e: any) { setErr(e.message); } finally { setBusy(false); }
  };
  useEffect(() => { if (!created.length && !plan) preview(); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const d = c.design || {};
  const cont = c.config.parameters.filter((p: any) => p.type !== "categorical");
  const show = plan || (created.length ? { method: d.method, quality: d.quality, seed: d.seed, n_init: d.n_init, coverage: d.coverage, points: created.map((r: any) => ({ params: r.params_set, source: r.source })), existing: d.existing } : null);

  return (
    <div className="stack" style={{ gap: 16 }}>
      <section className="card stack">
        <h3>{t("초기 실험 설계")} <span className="small muted">{t("변수 종류와 제약을 보고 방법을 자동으로 고릅니다")}</span></h3>
        {prior.length > 0 && <div className="notice">{t("불러온 실험 {{n}}건이 있습니다. 초기 실험 수 이상이고 공간을 고르게 덮으면 초기 설계를 건너뛰고 바로 ‘다음 실험 제안’으로 가도 됩니다. 부족하면 기존 점에서 먼 곳을 우선해 보충합니다.", { n: prior.length })}</div>}
        {err && <ErrorNote message={err} />}
        {created.length > 0 && !plan ? (
          <div className="row"><span className="tag ok">{t("확정됨")}</span><span className="small">{t("실험 {{n}}개가 실험 시트에 있습니다.", { n: created.length })}</span>
            <a className="btn sm" href={api.url(`/optimize/campaigns/${c.id}/export${qs({ fmt: "xlsx", sheet: true })}`)}>{t("실험 시트 내려받기(Excel)")}</a>
            <button className="btn sm ghost" onClick={preview}>{t("다른 설계 미리보기")}</button></div>
        ) : (
          <div className="row">
            <label className="field"><span>{t("난수 시드(비우면 자동, 저장되어 재현 가능)")}</span><input className="input" style={{ width: 140 }} value={seed} onChange={(e) => setSeed(e.target.value.replace(/\D/g, ""))} /></label>
            <button className="btn" onClick={preview} disabled={busy}>{t("다시 생성")}</button>
            {plan && plan.points.length > 0 && <button className="btn primary" onClick={() => confirm(created.length > 0)} disabled={busy}>{created.length ? t("이 설계로 교체(승인 상태 실험만)") : t("이 설계로 확정 → 실험 시트에 추가")}</button>}
            {plan && plan.skip_recommended && <span className="tag ok">{t("기존 데이터로 충분 — 초기 설계 생략 권장")}</span>}
          </div>
        )}
        {busy && !show && <Skeleton lines={4} />}
        {show && <>
          <div className="opt-cards">
            <div><div className="small muted">{t("방법")}</div><strong>{show.method}</strong></div>
            <div><div className="small muted">{t("실험 수")}</div><strong>{show.points.length}</strong> <span className="small muted">({t("초기 {{n}} + 반복점", { n: show.n_init })}{show.existing ? `, ${t("기존 {{n}}건 활용", { n: show.existing })}` : ""})</span></div>
            <div><div className="small muted">{t("최소 점간 거리 / 최대 상관계수")}</div><strong>{pv(show.quality?.min_distance)} / {pv(show.quality?.max_correlation)}</strong>
              {show.quality?.max_correlation != null && <span className={"tag " + (show.quality.max_correlation < 0.1 ? "ok" : "warn")} style={{ marginLeft: 6 }}>{show.quality.max_correlation < 0.1 ? t("목표 < 0.1 충족") : t("상관 다소 높음")}</span>}</div>
            <div><div className="small muted">{t("시드")}</div><strong>{show.seed ?? "—"}</strong></div>
          </div>
          {show.coverage && <p className="small" style={{ margin: 0 }}>{t("기존 데이터 덮임")}: {t("가장 큰 빈 공간")} {show.coverage.largest_gap} — {t(show.coverage.message)}</p>}
          {cont.length >= 2 && <PairScatter c={c} plan={show} prior={prior} />}
          <div className="table-wrap">
            <table className="table small">
              <thead><tr><th>{t("순서")}</th><th>{t("구분")}</th>{c.config.parameters.map((p: any) => <th key={p.name}>{p.name}{p.unit ? ` (${p.unit})` : ""}</th>)}</tr></thead>
              <tbody>{show.points.map((it: any, i: number) => <tr key={i}><td>{i + 1}</td><td>{t(SOURCE_KO[it.source] || it.source)}</td>{c.config.parameters.map((p: any) => <td key={p.name}>{pv(it.params[p.name])}</td>)}</tr>)}</tbody>
            </table>
          </div>
          <p className="small muted" style={{ margin: 0 }}>{t("실행 순서는 무작위로 섞었습니다(순서 효과가 변수 효과로 보이지 않게). 바꾸기 어려운 변수는 같은 수준끼리 묶은 블록 안에서만 섞습니다.")}</p>
        </>}
      </section>
    </div>
  );
}

function PairScatter({ c, plan, prior }: { c: any; plan: any; prior: any[] }) {
  const { t } = useTranslation();
  const cont = c.config.parameters.filter((p: any) => p.type !== "categorical");
  const pairs: [any, any][] = [];
  for (let i = 0; i < cont.length; i++) for (let j = i + 1; j < cont.length; j++) pairs.push([cont[i], cont[j]]);
  const [k, setK] = useState(0);
  const [px, py] = pairs[Math.min(k, pairs.length - 1)];
  const pts: SPoint[] = [
    ...prior.map((r: any) => ({ x: Number(r.params_set[px.name]), y: Number(r.params_set[py.name]), label: `#${r.seq}`, group: "old" })),
    ...plan.points.map((it: any, i: number) => ({ x: Number(it.params[px.name]), y: Number(it.params[py.name]), label: `${t("순서")} ${i + 1}`, group: it.source === "replicate" ? "rep" : "new" })),
  ].filter((p) => isFinite(p.x) && isFinite(p.y));
  return (
    <div className="stack" style={{ gap: 6 }}>
      <div className="row small"><span className="muted">{t("변수 쌍별 2D 산점도")}:</span>
        <select className="select" value={k} onChange={(e) => setK(Number(e.target.value))} aria-label={t("변수 쌍")}>{pairs.map(([a, b], i) => <option key={i} value={i}>{a.name} × {b.name}</option>)}</select></div>
      <ScatterChart height={260} xLabel={px.name + (px.unit ? ` (${px.unit})` : "")} yLabel={py.name + (py.unit ? ` (${py.unit})` : "")} points={pts}
        groups={{ new: { color: "var(--chart-series-1)", label: t("초기 설계") }, rep: { color: "var(--chart-series-2)", label: t("반복점") }, old: { color: "var(--chart-axis)", ring: true, label: t("불러온 기존 실험") } }} />
    </div>
  );
}

// ---------------- 실험 기록 ----------------
function RunsTab({ c, reload, toast }: { c: any; reload: () => void; toast: (m: string) => void }) {
  const { t } = useTranslation();
  const [filter, setFilter] = useState("todo");
  const [edit, setEdit] = useState<any>(null);
  const [adding, setAdding] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const objs = c.config.outcomes;
  const list = c.runs.filter((r: any) => filter === "all" ? true : filter === "todo" ? ["approved", "running"].includes(r.status) : filter === "flag" ? r.quality_flags.length > 0 : r.status === filter);
  const patch = async (r: any, body: any, msg?: string) => {
    setErr(null);
    try { await api.patch(`/optimize/runs/${r.id}`, body); if (msg) toast(msg); reload(); } catch (e: any) { setErr(e.message); }
  };
  const upload = async (f: File) => {
    const fd = new FormData(); fd.append("file", f);
    try { const r = await api.upload(`/optimize/campaigns/${c.id}/results-upload`, fd); toast(t("결과 {{n}}건을 반영했습니다.", { n: r.updated }) + (r.skipped.length ? ` (${t("건너뜀")} ${r.skipped.length})` : "")); reload(); }
    catch (e: any) { setErr(e.message); }
  };
  return (
    <section className="card stack">
      <div className="panel-title" style={{ marginBottom: 0 }}>
        <div className="row">
          {[["todo", "진행할 실험"], ["proposed", "제안됨"], ["completed", "완료"], ["flag", "품질 표시"], ["excluded", "제외"], ["all", "전체"]].map(([k, l]) => (
            <button key={k} className={"chip" + (filter === k ? " on" : "")} aria-pressed={filter === k} onClick={() => setFilter(k)}>{t(l)}</button>))}
        </div>
        <div className="row">
          <a className="btn sm" href={api.url(`/optimize/campaigns/${c.id}/export${qs({ fmt: "xlsx", sheet: true })}`)}>{t("실험 시트 내려받기")}</a>
          <label className="btn sm">{t("결과 파일 올리기")}<input type="file" accept=".csv,.xlsx" hidden onChange={(e) => e.target.files?.[0] && upload(e.target.files[0])} /></label>
          <button className="btn sm primary" onClick={() => setAdding(true)}>+ {t("수동 추가")}</button>
        </div>
      </div>
      <p className="small muted" style={{ margin: 0 }}>{t("결과값을 입력하고 저장하면 완료로 바뀝니다. 실측 조건이 설정값과 다르면 ‘상세’에서 실측값을 넣으세요(학습에 실측값을 씁니다). 결과가 있는 실험은 삭제하지 않고 사유와 함께 ‘제외’합니다.")}</p>
      {err && <ErrorNote message={err} />}
      {list.length === 0 ? <Empty title={t("해당하는 실험이 없습니다")} /> : (
        <div className="table-wrap" style={{ maxHeight: 620 }}>
          <table className="table small opt-runs">
            <thead><tr><th>#</th><th>{t("라운드")}</th><th>{t("구분")}</th><th>{t("상태")}</th>
              {c.config.parameters.map((p: any) => <th key={p.name}>{p.name}{p.unit ? ` (${p.unit})` : ""}</th>)}
              {objs.map((o: any) => <th key={o.name} className="out-col">{o.name}{o.unit ? ` (${o.unit})` : ""}</th>)}<th>{t("동작")}</th></tr></thead>
            <tbody>{list.map((r: any) => <RunRow key={r.id} c={c} r={r} patch={patch} onDetail={() => setEdit(r)} />)}</tbody>
          </table>
        </div>
      )}
      {edit && <RunDetail c={c} r={edit} onClose={() => setEdit(null)} patch={async (b: any, m?: string) => { await patch(edit, b, m); setEdit(null); }} />}
      {adding && <ManualAdd c={c} onClose={() => setAdding(false)} done={() => { setAdding(false); reload(); toast(t("실험을 추가했습니다.")); }} />}
    </section>
  );
}

function RunRow({ c, r, patch, onDetail }: { c: any; r: any; patch: (r: any, b: any, m?: string) => Promise<void>; onDetail: () => void }) {
  const { t } = useTranslation();
  const editable = ["approved", "running", "failed"].includes(r.status);
  const [vals, setVals] = useState<Record<string, string>>(() => Object.fromEntries(c.config.outcomes.map((o: any) => [o.name, r.outcomes[o.name] ?? ""])));
  const dirty = c.config.outcomes.some((o: any) => String(vals[o.name] ?? "") !== String(r.outcomes[o.name] ?? ""));
  const save = (e: FormEvent) => { e.preventDefault(); patch(r, { outcomes: vals }, t("결과를 저장했습니다.")); };
  return (
    <tr className={r.quality_flags.length ? "hl" : ""}>
      <td>{r.seq}</td><td>{r.batch}</td><td>{t(SOURCE_KO[r.source] || r.source)}</td>
      <td><span className={"tag " + (STATUS_TAG[r.status] ?? "")}>{t(STATUS_KO[r.status])}</span>{r.reason && <div className="small muted" title={r.reason}>{r.reason.slice(0, 24)}</div>}</td>
      {c.config.parameters.map((p: any) => <td key={p.name}>{pv(r.params_set[p.name])}{r.params_actual?.[p.name] != null && <div className="small muted">{t("실측")} {pv(r.params_actual[p.name])}</div>}</td>)}
      {c.config.outcomes.map((o: any) => (
        <td key={o.name} className="out-col">{editable ? (
          <input className="input" style={{ width: 80 }} inputMode="decimal" aria-label={`#${r.seq} ${o.name}`} value={vals[o.name]} form={`run-${r.id}`}
            onChange={(e) => setVals({ ...vals, [o.name]: e.target.value })} />
        ) : pv(r.outcomes[o.name])}</td>
      ))}
      <td>
        <form id={`run-${r.id}`} onSubmit={save} className="row" style={{ gap: 4, flexWrap: "nowrap" }}>
          {editable && <button className="btn sm primary" disabled={!dirty}>{t("저장")}</button>}
          {r.status === "approved" && <button type="button" className="btn sm" onClick={() => patch(r, { status: "running" })}>{t("시작")}</button>}
          <button type="button" className="btn sm ghost" onClick={onDetail}>{t("상세")}</button>
        </form>
        {r.quality_flags.length > 0 && <div className="small" style={{ color: "var(--color-warning)" }} title={r.quality_flags.join("\n")}>⚠ {r.quality_flags[0]}{r.quality_flags.length > 1 ? ` 외 ${r.quality_flags.length - 1}` : ""}</div>}
      </td>
    </tr>
  );
}

function RunDetail({ c, r, onClose, patch }: { c: any; r: any; onClose: () => void; patch: (b: any, m?: string) => Promise<void> }) {
  const { t } = useTranslation();
  const [actual, setActual] = useState<Record<string, string>>(() => Object.fromEntries(c.config.parameters.map((p: any) => [p.name, r.params_actual?.[p.name] ?? ""])));
  const [reason, setReason] = useState("");
  const [kind, setKind] = useState("equipment");
  const [notes, setNotes] = useState(r.notes || "");
  return (
    <Modal title={t("실험 #{{n}}", { n: r.seq })} onClose={onClose}>
      <div className="small muted">{t(SOURCE_KO[r.source] || r.source)} · {t(STATUS_KO[r.status])} · {t("라운드")} {r.batch}{r.note_id && <> · <Link to={`/notes?note=${r.note_id}`}>{t("연구 노트")}</Link></>}</div>
      {Object.keys(r.original_params || {}).length > 0 && <p className="small" style={{ margin: 0 }}>{t("원래 제안값")}: {Object.entries(r.original_params).map(([k, v]) => `${k}=${pv(v)}`).join(", ")}</p>}
      {r.quality_flags.length > 0 && <div className="notice warn"><strong>{t("품질 표시")}</strong><ul className="tight">{r.quality_flags.map((f: string) => <li key={f}>{f}</li>)}</ul>{t("자동으로 빼지 않습니다. 제외 여부를 직접 결정하세요.")}</div>}
      <div className="stack" style={{ gap: 6 }}>
        <strong className="small">{t("실측 조건(설정값과 다를 때)")}</strong>
        <div className="cfg-budget">{c.config.parameters.map((p: any) => (
          <label key={p.name} className="field"><span>{p.name} <span className="muted">({t("설정")} {pv(r.params_set[p.name])})</span></span>
            <input className="input" value={actual[p.name]} onChange={(e) => setActual({ ...actual, [p.name]: e.target.value })} /></label>))}</div>
        <label className="field"><span>{t("메모")}</span><textarea className="textarea" rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} /></label>
        <button className="btn sm primary" style={{ alignSelf: "flex-start" }} onClick={() => patch({ params_actual: actual, notes }, t("저장했습니다."))}>{t("실측값·메모 저장")}</button>
      </div>
      <hr className="sep" />
      <div className="stack" style={{ gap: 6 }}>
        <label className="field"><span>{t("사유(실패·제외·거절 시 필수)")}</span><input className="input" value={reason} onChange={(e) => setReason(e.target.value)} /></label>
        <div className="row">
          {["approved", "running"].includes(r.status) && <>
            <select className="select" value={kind} onChange={(e) => setKind(e.target.value)} aria-label={t("실패 종류")}>
              <option value="equipment">{t("장비·작업 오류(같은 조건 재실험 대기열에 추가)")}</option>
              <option value="condition">{t("조건 자체가 실패(측정 불가·반응 안 됨 → 비슷한 영역 회피)")}</option></select>
            <button className="btn sm" onClick={() => patch({ status: "failed", failure_kind: kind, reason }, t("실패로 기록했습니다."))}>{t("실패로 기록")}</button></>}
          {r.status === "completed" && <button className="btn sm" disabled={!reason.trim()} onClick={() => patch({ status: "excluded", reason }, t("학습에서 제외했습니다."))}>{t("제외")}</button>}
          {r.status === "excluded" && <button className="btn sm" onClick={() => patch({ status: "completed" }, t("제외를 되돌렸습니다."))}>{t("제외 되돌리기")}</button>}
          {["proposed", "approved"].includes(r.status) && <button className="btn sm" disabled={!reason.trim()} onClick={() => patch({ status: "rejected", reason }, t("거절했습니다."))}>{t("거절")}</button>}
        </div>
      </div>
    </Modal>
  );
}

function ManualAdd({ c, onClose, done, initial }: { c: any; onClose: () => void; done: () => void; initial?: Record<string, any> }) {
  const { t } = useTranslation();
  const [p, setP] = useState<Record<string, string>>(() => Object.fromEntries(c.config.parameters.map((x: any) => [x.name, initial?.[x.name] ?? ""])));
  const [o, setO] = useState<Record<string, string>>({});
  const [src, setSrc] = useState("manual");
  const [count, setCount] = useState(1);
  const [err, setErr] = useState<string | null>(null);
  const submit = async (e: FormEvent) => {
    e.preventDefault(); setErr(null);
    try { await api.post(`/optimize/campaigns/${c.id}/runs`, { runs: Array.from({ length: count }, () => ({ params_set: p, outcomes: o, source: src })) }); done(); }
    catch (er: any) { setErr(er.message); }
  };
  return (
    <Modal title={t("실험 수동 추가")} onClose={onClose}>
      <form className="stack" onSubmit={submit}>
        <div className="row"><label className="field"><span>{t("구분")}</span><select className="select" value={src} onChange={(e) => setSrc(e.target.value)}>
          <option value="manual">{t("수동(연구자가 정한 조건)")}</option><option value="confirm">{t("확인 실험(추천 조건 반복)")}</option></select></label>
          <label className="field"><span>{t("반복 횟수")}</span><input type="number" min={1} max={10} className="input" style={{ width: 80 }} value={count} onChange={(e) => setCount(Math.max(1, Math.min(10, Number(e.target.value) || 1)))} /></label></div>
        <div className="cfg-budget">{c.config.parameters.map((x: any) => (
          <label key={x.name} className="field"><span>{x.name}{x.unit ? ` (${x.unit})` : ""}</span>
            {x.type === "categorical" || x.type === "discrete" ? (
              <select className="select" required value={p[x.name]} onChange={(e) => setP({ ...p, [x.name]: e.target.value })}><option value="">{t("선택")}</option>{x.values.map((v: any) => <option key={v} value={v}>{v}</option>)}</select>
            ) : <input className="input" required inputMode="decimal" placeholder={`${x.bounds[0]} – ${x.bounds[1]}`} value={p[x.name]} onChange={(e) => setP({ ...p, [x.name]: e.target.value })} />}</label>))}</div>
        <div className="cfg-budget">{c.config.outcomes.map((x: any) => (
          <label key={x.name} className="field"><span>{x.name}{x.unit ? ` (${x.unit})` : ""} <span className="muted">({t("비우면 승인 상태로 추가")})</span></span>
            <input className="input" inputMode="decimal" value={o[x.name] ?? ""} onChange={(e) => setO({ ...o, [x.name]: e.target.value })} /></label>))}</div>
        {err && <ErrorNote message={err} />}
        <div className="row" style={{ justifyContent: "flex-end" }}><button type="button" className="btn" onClick={onClose}>{t("취소")}</button><button className="btn primary">{t("추가")}</button></div>
      </form>
    </Modal>
  );
}

// ---------------- 다음 실험 제안 ----------------
function SuggestTab({ c, reload, toast, goRuns }: { c: any; reload: () => void; toast: (m: string) => void; goRuns: () => void }) {
  const { t } = useTranslation();
  const { job, running, track } = useJob((j) => { reload(); if (j.status === "done") toast(t("후보 {{n}}개를 제안했습니다.", { n: j.result?.created ?? 0 })); });
  const [count, setCount] = useState(String(c.config.budget.batch_size));
  const [mode, setMode] = useState("auto");
  const [err, setErr] = useState<string | null>(null);
  const [rej, setRej] = useState<any>(null);
  const [mod, setMod] = useState<any>(null);
  const [adding, setAdding] = useState(false);
  const props = c.runs.filter((r: any) => r.status === "proposed");
  const rejectedLast = c.runs.filter((r: any) => r.status === "rejected" && r.batch === Math.max(0, ...c.runs.map((x: any) => x.batch))).length;
  const ls = c.latest_suggestion;
  const ask = async (n?: number) => {
    setErr(null);
    try { const r = await api.post(`/optimize/campaigns/${c.id}/suggest`, { count: n ?? (Number(count) || null), explore: mode === "auto" ? null : mode === "explore" }); track(r.job_id); }
    catch (e: any) { setErr(e.message); }
  };
  const act = async (r: any, body: any, msg: string) => {
    setErr(null);
    try { await api.patch(`/optimize/runs/${r.id}`, body); toast(msg); reload(); } catch (e: any) { setErr(e.message); }
  };
  const outs = c.config.outcomes.filter((o: any) => o.role !== "observe");
  return (
    <div className="stack" style={{ gap: 16 }}>
      <section className="card stack">
        <div className="row">
          <label className="field"><span>{t("후보 수(배치)")}</span><input className="input" style={{ width: 80 }} value={count} onChange={(e) => setCount(e.target.value.replace(/\D/g, ""))} /></label>
          <label className="field"><span>{t("탐색 비중")}</span><select className="select" value={mode} onChange={(e) => setMode(e.target.value)}>
            <option value="auto">{t("자동(초반·모델 경고 시 탐색 강화)")}</option><option value="explore">{t("탐색 강화(UCB)")}</option><option value="exploit">{t("기대 개선량 기준")}</option></select></label>
          <button className="btn primary" onClick={() => ask()} disabled={running}>{t("다음 실험 제안 받기")}</button>
          {rejectedLast > 0 && <button className="btn" onClick={() => ask(rejectedLast)} disabled={running}>{t("거절한 {{n}}자리 다시 제안", { n: rejectedLast })}</button>}
          <button className="btn" onClick={() => setAdding(true)}>+ {t("수동 추가")}</button>
        </div>
        <p className="small muted" style={{ margin: 0 }}>{t("결과값마다 Gaussian Process(Matérn 5/2 + ARD)를 다시 학습하고, 획득함수로 후보를 함께 고릅니다. 진행 중인 실험은 가상 결과로 미리 반영해 겹치지 않는 후보가 나옵니다.")}</p>
        <JobProgress job={job} />
        {job?.status === "error" && <ErrorNote message={job.message} />}
        {err && <ErrorNote message={err} />}
        {ls && <div className="small"><strong>{t("최근 제안")}</strong> · {t("라운드")} {ls.batch} · {ls.acquisition} · {t("모델 v{{v}}", { v: c.model?.version })}
          {ls.info?.explore_reasons?.length > 0 && <> · <span className="tag warn">{t("탐색 강화")}</span> {ls.info.explore_reasons.join(" / ")}</>}
          {ls.info?.cost_aware?.length > 0 && <> · {t("바꾸기 어려운 변수")}: {ls.info.cost_aware.map((x: any) => `${x.slot}번 ${x.decision}${x.ratio ? ` (a_new/a_exist ${fmt(x.ratio)})` : ""}`).join(", ")} · {t("남은 새 수준 {{n}}회", { n: ls.info.high_cost_changes_left })}</>}
          {ls.info?.skipped?.out_of_bounds > 0 && <> · {t("범위 밖 {{n}}건 학습 제외", { n: ls.info.skipped.out_of_bounds })}</>}</div>}
      </section>

      {props.length === 0 ? <Empty title={t("검토할 제안이 없습니다")}>{t("‘다음 실험 제안 받기’를 누르세요. 목표 결과값이 있는 완료 실험이 3개 이상 필요합니다.")}</Empty> : (
        <section className="card stack">
          <h3>{t("검토 대기 {{n}}건", { n: props.length })} <span className="small muted">{t("승인하면 실험 시트에 들어갑니다")}</span></h3>
          <div className="table-wrap" style={{ maxHeight: "none" }}>
            <table className="table small">
              <thead><tr><th>{t("순위")}</th><th>{t("조건")}</th>{outs.map((o: any) => <th key={o.name}>{t("예측")} {o.name}</th>)}<th>{t("제약 만족 확률")}</th><th>{t("획득값")}</th><th>{t("성격")}</th><th>{t("가장 가까운 실험")}</th><th>{t("검토")}</th></tr></thead>
              <tbody>
                {props.map((r: any) => {
                  const pi = r.proposal_info || {};
                  const pc = Object.values(pi.p_constraints || {}) as number[];
                  const ptot = pc.length ? pc.reduce((a, b) => a * b, 1) * (pi.p_feasible ?? 1) : pi.p_feasible;
                  return (
                    <tr key={r.id}>
                      <td>{pi.rank ?? (r.source === "reference" ? t("기준점") : "—")}</td>
                      <td><ParamList p={r.params_set} />{r.notes && <div className="small muted">{r.notes}</div>}</td>
                      {outs.map((o: any) => <td key={o.name}>{pi.predictions?.[o.name] ? `${fmt(pi.predictions[o.name].mean)} ± ${fmt(pi.predictions[o.name].sd, 2)}` : "—"}</td>)}
                      <td>{ptot != null ? `${Math.round(ptot * 100)} %` : "—"}</td>
                      <td>{pi.acq != null ? fmt(pi.acq) : "—"}</td>
                      <td>{pi.character ? <span className={"tag " + (pi.character === "활용" ? "ok" : "info")} title={pi.character === "활용" ? t("예측이 좋은 곳") : t("불확실성이 큰 곳")}>{t(pi.character)}</span> : "—"}</td>
                      <td>{pi.nearest?.seq ? `#${pi.nearest.seq} (${t("거리")} ${fmt(pi.nearest.distance, 2)})` : "—"}</td>
                      <td><div className="row" style={{ gap: 4, flexWrap: "nowrap" }}>
                        <button className="btn sm primary" onClick={() => act(r, { status: "approved" }, t("승인했습니다."))}>{t("승인")}</button>
                        <button className="btn sm" onClick={() => setMod(r)}>{t("수정")}</button>
                        <button className="btn sm ghost" onClick={() => setRej(r)}>{t("거절")}</button></div></td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <div className="row"><button className="btn" onClick={async () => { for (const r of props) await api.patch(`/optimize/runs/${r.id}`, { status: "approved" }); toast(t("모두 승인했습니다.")); reload(); }}>{t("모두 승인")}</button>
            <button className="btn ghost" onClick={goRuns}>{t("실험 기록으로 이동")}</button></div>
        </section>
      )}
      {rej && <RejectModal r={rej} onClose={() => setRej(null)} submit={(reason, forbid) => { act(rej, { status: "rejected", reason, forbid_nearby: forbid }, forbid ? t("거절하고 주변을 금지 영역으로 추가했습니다.") : t("거절했습니다.")); setRej(null); }} />}
      {mod && <ModifyModal c={c} r={mod} onClose={() => setMod(null)} submit={(params) => { act(mod, { params_set: params, status: "approved" }, t("수정 후 승인했습니다(원래 제안값은 보관).")); setMod(null); }} />}
      {adding && <ManualAdd c={c} onClose={() => setAdding(false)} done={() => { setAdding(false); reload(); toast(t("실험을 추가했습니다.")); }} />}
    </div>
  );
}

function RejectModal({ r, onClose, submit }: { r: any; onClose: () => void; submit: (reason: string, forbid: boolean) => void }) {
  const { t } = useTranslation();
  const [reason, setReason] = useState("");
  const [forbid, setForbid] = useState(false);
  return (
    <Modal title={t("제안 #{{n}} 거절", { n: r.seq })} onClose={onClose}>
      <label className="field"><span>{t("사유")}</span><input className="input" autoFocus value={reason} onChange={(e) => setReason(e.target.value)} placeholder={t("예: 장비 온도 한계, 안전 문제")} /></label>
      <label className="row small"><input type="checkbox" checked={forbid} onChange={(e) => setForbid(e.target.checked)} /> {t("이 조건 주변(연속 변수 ±5 %)을 금지 영역으로 추가(설정 새 버전)")}</label>
      <div className="row" style={{ justifyContent: "flex-end" }}><button className="btn" onClick={onClose}>{t("취소")}</button><button className="btn primary" disabled={!reason.trim()} onClick={() => submit(reason, forbid)}>{t("거절")}</button></div>
    </Modal>
  );
}

function ModifyModal({ c, r, onClose, submit }: { c: any; r: any; onClose: () => void; submit: (p: any) => void }) {
  const { t } = useTranslation();
  const [p, setP] = useState<Record<string, any>>({ ...r.params_set });
  return (
    <Modal title={t("제안 #{{n}} 수정 후 승인", { n: r.seq })} onClose={onClose}>
      <div className="cfg-budget">{c.config.parameters.map((x: any) => (
        <label key={x.name} className="field"><span>{x.name}{x.unit ? ` (${x.unit})` : ""} <span className="muted">{t("제안")} {pv(r.params_set[x.name])}</span></span>
          {x.type === "categorical" || x.type === "discrete" ? <select className="select" value={p[x.name] ?? ""} onChange={(e) => setP({ ...p, [x.name]: x.type === "discrete" ? Number(e.target.value) : e.target.value })}>{x.values.map((v: any) => <option key={v} value={v}>{v}</option>)}</select>
            : <input className="input" value={p[x.name] ?? ""} onChange={(e) => setP({ ...p, [x.name]: e.target.value })} />}</label>))}</div>
      <p className="small muted" style={{ margin: 0 }}>{t("수동(manual) 실험으로 저장되고 원래 제안값도 함께 남습니다.")}</p>
      <div className="row" style={{ justifyContent: "flex-end" }}><button className="btn" onClick={onClose}>{t("취소")}</button><button className="btn primary" onClick={() => submit(p)}>{t("수정 후 승인")}</button></div>
    </Modal>
  );
}

// ---------------- 설정 ----------------
function ConfigTab({ c, reload, toast }: { c: any; reload: () => void; toast: (m: string) => void }) {
  const { t } = useTranslation();
  const [st, setSt] = useState<EState>(() => fromConfig(c.config));
  const cfg = useMemo(() => toConfig(st), [st]);
  const v = useValidation(cfg);
  const [err, setErr] = useState<string | null>(null);
  const changed = JSON.stringify(cfg) !== JSON.stringify(toConfig(fromConfig(c.config)));
  const save = async () => {
    setErr(null);
    try { await api.put(`/optimize/campaigns/${c.id}/config`, { config: cfg }); toast(t("설정을 새 버전으로 저장했습니다.")); reload(); }
    catch (e: any) { setErr(e.message); }
  };
  return (
    <div className="opt-config-layout">
      <section className="card stack">
        <div className="notice">{t("캠페인이 시작된 뒤에는 설정을 직접 고치지 않고 새 버전(v{{v}} → v{{n}})으로 저장합니다. 변수 범위를 바꾸면 기존 데이터는 그대로 두고, 새 범위 밖의 실험만 학습에서 빠집니다.", { v: c.config_version, n: c.config_version + 1 })}</div>
        <ConfigEditor value={st} onChange={setSt} />
      </section>
      <aside className="stack opt-config-side">
        <section className="card stack"><h2>{t("검증")}</h2><ValidationBox v={v} /></section>
        {err && <ErrorNote message={err} />}
        <div className="row"><button className="btn primary" disabled={!changed || !v || v.errors?.length > 0} onClick={save}>{t("새 버전으로 저장")}</button>
          <button className="btn" disabled={!changed} onClick={() => setSt(fromConfig(c.config))}>{t("되돌리기")}</button></div>
      </aside>
    </div>
  );
}

// ---------------- 이력 ----------------
function HistoryTab({ c }: { c: any }) {
  const { t } = useTranslation();
  const ex = (fmt_: string, sheet = false) => api.url(`/optimize/campaigns/${c.id}/export${qs({ fmt: fmt_, sheet: sheet || undefined })}`);
  return (
    <div className="stack" style={{ gap: 16 }}>
      <section className="card stack">
        <h3>{t("내보내기")}</h3>
        <div className="row">
          <a className="btn" href={ex("csv")}>{t("전체 실험 기록 CSV")}</a>
          <a className="btn" href={ex("xlsx")}>{t("전체 실험 기록 Excel")}</a>
          <a className="btn" href={ex("xlsx", true)}>{t("진행할 실험 시트")}</a>
          <a className="btn" href={ex("config")}>{t("설정·모델 버전(YAML, 재현용)")}</a>
        </div>
        <p className="small muted" style={{ margin: 0 }}>{t("그래프와 표는 ‘분석 대시보드’에서 브라우저 인쇄(PDF로 저장)로 보고서를 만들 수 있습니다.")}</p>
      </section>
      <section className="card stack">
        <h3>{t("설정 버전")}</h3>
        <ul className="tight">{[...(c.config_history || [])].reverse().map((h: any) => <li key={h.version}>v{h.version} · {h.at?.replace("T", " ")} · {h.note}</li>)}</ul>
      </section>
      {c.model && <section className="card stack">
        <h3>{t("최근 모델")} v{c.model.version}</h3>
        <p className="small" style={{ margin: 0 }}>{c.model.kind} · {t("학습 실험 {{n}}건", { n: c.model.n })} · {c.model.created_at?.replace("T", " ").slice(0, 19)}</p>
        <div className="table-wrap" style={{ maxHeight: "none" }}><table className="table small">
          <thead><tr><th>{t("결과값")}</th><th>n</th><th>R² (LOO)</th><th>RMSE</th><th>{t("구간 포함률")}</th><th>{t("노이즈 σ(내부)")}</th><th>{t("길이척도")}</th></tr></thead>
          <tbody>{Object.entries(c.model.info).map(([k, m]: [string, any]) => <tr key={k}><td>{k}</td><td>{m.n}</td><td>{m.cv ? fmt(m.cv.r2) : "—"}</td><td>{m.cv ? fmt(m.cv.rmse) : "—"}</td><td>{m.cv ? `${Math.round(m.cv.coverage * 100)} %` : "—"}</td><td>{fmt(m.noise_sd_internal)}</td>
            <td>{m.lengthscales ? Object.entries(m.lengthscales).map(([p, l]) => `${p} ${fmt(l as number, 2)}`).join(", ") : t(m.status)}</td></tr>)}</tbody>
        </table></div>
      </section>}
    </div>
  );
}
