import { useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { api } from "../../api";
import ConfigEditor, { EState, fromConfig, toConfig, useValidation, ValidationBox } from "../../components/optimize/ConfigEditor";
import { ErrorNote, PageHead, Skeleton } from "../../components/ui";
import { useApi } from "../../hooks";

// 새 캠페인 만들기: 0) 새로 시작 / 이전 데이터 불러오기 → (열 매핑) → 1·2) 설정과 검증 → (호환성 검사) → 생성

type Step = "source" | "mapping" | "config" | "check";
const ROLE_KO: Record<string, string> = { param: "변수", fixed: "고정 조건", outcome: "결과값", ignore: "무시" };
const STATUS_KO: Record<string, [string, string]> = {
  include: ["포함", "ok"], flagged: ["포함(품질 표시)", "warn"], exclude: ["제외", "neutral"], out_of_bounds: ["범위 밖(학습 제외·기록 보관)", "info"],
};

export default function OptimizeNew() {
  const { t } = useTranslation();
  const nav = useNavigate();
  const [params] = useSearchParams();
  const templates = useApi<any[]>("/optimize/templates");
  const campaigns = useApi<any[]>("/optimize/campaigns");
  const files = useApi<any[]>("/files");
  const [step, setStep] = useState<Step>("source");
  const [mode, setMode] = useState<"new" | "import">(params.get("file") ? "import" : "new");
  const [imp, setImp] = useState<any>(null);
  const [cfg, setCfg] = useState<EState | null>(null);
  const [check, setCheck] = useState<any>(null);
  const [include, setInclude] = useState<Record<string, boolean>>({});
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const config = useMemo(() => (cfg ? toConfig(cfg) : null), [cfg]);
  const v = useValidation(config);
  const tables = (files.data || []).filter((f) => f.kind === "table");

  const run = async (fn: () => Promise<void>) => { setBusy(true); setErr(null); try { await fn(); } catch (e: any) { setErr(e.message); } finally { setBusy(false); } };

  // 연구 노트 첨부 파일에서 바로 시작(/optimize/new?file=ID)
  useEffect(() => {
    const fid = params.get("file");
    if (fid && !imp) run(async () => { const fd = new FormData(); fd.append("file_id", fid); const r = await api.upload("/optimize/imports", fd); setImp(r); setStep("mapping"); });
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const startTemplate = (tp: any) => { setCfg(fromConfig(tp.config)); setImp(null); setStep("config"); };
  const upload = (f: File) => run(async () => { const fd = new FormData(); fd.append("file", f); setImp(await api.upload("/optimize/imports", fd)); setStep("mapping"); });
  const fromFile = (fid: number) => run(async () => { const fd = new FormData(); fd.append("file_id", String(fid)); setImp(await api.upload("/optimize/imports", fd)); setStep("mapping"); });
  const fromCampaign = (cid: number) => run(async () => {
    const fd = new FormData(); fd.append("campaign_id", String(cid));
    const r = await api.upload("/optimize/imports", fd); setImp(r); setCfg(fromConfig(r.draft_config)); setStep("config");
  });
  const setCol = (i: number, patch: any) => setImp({ ...imp, mapping: imp.mapping.map((c: any) => (c.index === i ? { ...c, ...patch } : c)) });
  const saveMapping = () => run(async () => {
    const r = await api.put(`/optimize/imports/${imp.id}`, { mapping: imp.mapping });
    setImp(r); setCfg(fromConfig(r.draft_config)); setStep("config");
  });
  const doCheck = () => run(async () => {
    const r = await api.post(`/optimize/imports/${imp.id}/check`, { config });
    if (r.errors?.length) { setErr(r.errors.join(" / ")); return; }
    setCheck(r); setInclude({}); setStep("check");
  });
  const create = () => run(async () => {
    const c = await api.post("/optimize/campaigns", { config, import_id: imp?.id ?? null, include_rows: include });
    nav(`/optimize/${c.id}`);
  });

  const steps: [Step, string][] = mode === "import"
    ? [["source", "데이터 원본"], ...(imp?.source_kind === "campaign" ? [] : [["mapping", "열 매핑"]] as [Step, string][]), ["config", "설정 확정"], ["check", "호환성 검사"]]
    : [["source", "시작 방법"], ["config", "설정"]];

  return (
    <>
      <PageHead title={t("새 실험 최적화 캠페인")} desc={t("변수·결과값·제약·예산을 설정하면 초기 실험 설계(LHS)부터 베이지안 최적화 제안까지 같은 규칙으로 진행합니다.")}>
        <Link className="btn" to="/optimize">{t("목록으로")}</Link>
      </PageHead>
      <ol className="steps" aria-label={t("진행 단계")}>
        {steps.map(([k, l], i) => <li key={k} className={k === step ? "on" : steps.findIndex((s) => s[0] === step) > i ? "done" : ""}><span>{i + 1}</span>{t(l)}</li>)}
      </ol>
      {err && <div style={{ marginBottom: 12 }}><ErrorNote message={err} /></div>}

      {step === "source" && (
        <div className="opt-choice">
          <section className={"card stack choice" + (mode === "new" ? " on" : "")}>
            <label className="row"><input type="radio" name="mode" checked={mode === "new"} onChange={() => setMode("new")} /><h2>{t("새로 시작 (초기 조건 없음)")}</h2></label>
            <p className="muted small" style={{ margin: 0 }}>{t("기존 실험 데이터 없이 설정부터 작성합니다. 초기 설계(LHS)로 공간을 고르게 덮은 뒤 베이지안 최적화를 진행합니다.")}</p>
            {mode === "new" && (templates.loading ? <Skeleton /> : (
              <div className="stack" style={{ gap: 6 }}>
                <span className="small muted">{t("템플릿에서 시작")}</span>
                {(templates.data || []).map((tp) => <button key={tp.id} className="btn" style={{ justifyContent: "flex-start" }} onClick={() => startTemplate(tp)}>{t(tp.name)}</button>)}
              </div>
            ))}
          </section>
          <section className={"card stack choice" + (mode === "import" ? " on" : "")}>
            <label className="row"><input type="radio" name="mode" checked={mode === "import"} onChange={() => setMode("import")} /><h2>{t("이전 데이터 불러오기 (초기 조건 있음)")}</h2></label>
            <p className="muted small" style={{ margin: 0 }}>{t("같은 실험계의 이전 데이터로 설정 초안을 만들고, 호환되는 실험을 기존 데이터로 합칩니다. 충분하면 초기 설계를 건너뜁니다.")}</p>
            {mode === "import" && (
              <div className="stack" style={{ gap: 10 }}>
                <label className="field"><span>{t("외부 파일 (CSV, Excel — 한 행 = 한 실험)")}</span>
                  <input type="file" accept=".csv,.tsv,.txt,.xlsx,.xlsm" disabled={busy} onChange={(e) => e.target.files?.[0] && upload(e.target.files[0])} /></label>
                <label className="field"><span>{t("연구 노트에 첨부한 표 파일")}</span>
                  <select className="select" defaultValue="" disabled={busy || !tables.length} onChange={(e) => e.target.value && fromFile(Number(e.target.value))}>
                    <option value="">{tables.length ? t("파일 선택…") : t("첨부된 CSV/Excel 파일이 없습니다")}</option>
                    {tables.map((f) => <option key={f.id} value={f.id}>{f.filename}</option>)}
                  </select></label>
                <label className="field"><span>{t("이 앱의 이전 캠페인 (설정·실험 기록 그대로)")}</span>
                  <select className="select" defaultValue="" disabled={busy || !(campaigns.data || []).length} onChange={(e) => e.target.value && fromCampaign(Number(e.target.value))}>
                    <option value="">{(campaigns.data || []).length ? t("캠페인 선택…") : t("이전 캠페인이 없습니다")}</option>
                    {(campaigns.data || []).map((c) => <option key={c.id} value={c.id}>{c.name} ({t("완료 {{n}}회", { n: c.completed })})</option>)}
                  </select></label>
                {busy && <Skeleton lines={2} />}
              </div>
            )}
          </section>
        </div>
      )}

      {step === "mapping" && imp && (
        <section className="card stack">
          <div className="panel-title" style={{ marginBottom: 0 }}><h2>{t("열 매핑")} · {imp.filename}</h2><span className="small muted">{t("{{n}}행", { n: imp.n_rows })}</span></div>
          <p className="small muted" style={{ margin: 0 }}>{t("열 이름과 값을 보고 역할을 추천했습니다. 단위를 바꾸려면 ‘변환’을 고르세요(예: K → °C). 범주 값의 대소문자·공백은 자동으로 통일됩니다.")}</p>
          <div className="table-wrap">
            <table className="table">
              <thead><tr><th>{t("원래 열")}</th><th>{t("예시 값")}</th><th>{t("역할")}</th><th>{t("이름")}</th><th>{t("종류")}</th><th>{t("단위")}</th><th>{t("변환")}</th></tr></thead>
              <tbody>
                {imp.mapping.map((c: any) => (
                  <tr key={c.index} className={c.issue_rows?.length ? "hl" : ""}>
                    <td className="mono small">{c.column}</td>
                    <td className="small muted">{c.sample.join(", ")}{c.issue_rows?.length ? <div className="small" style={{ color: "var(--color-warning)" }}>{t("빈 칸·숫자 아님: {{r}}행", { r: c.issue_rows.slice(0, 6).join(", ") })}</div> : null}</td>
                    <td><select className="select" aria-label={`${c.column} ${t("역할")}`} value={c.role} onChange={(e) => setCol(c.index, { role: e.target.value })}>
                      {Object.entries(ROLE_KO).map(([k, l]) => <option key={k} value={k}>{t(l)}</option>)}</select></td>
                    <td><input className="input" style={{ width: 140 }} aria-label={`${c.column} ${t("이름")}`} value={c.name} onChange={(e) => setCol(c.index, { name: e.target.value })} disabled={c.role === "ignore"} /></td>
                    <td><select className="select" aria-label={`${c.column} ${t("종류")}`} value={c.type} onChange={(e) => setCol(c.index, { type: e.target.value })} disabled={c.role !== "param"}>
                      <option value="continuous">{t("연속")}</option><option value="integer">{t("정수")}</option><option value="discrete">{t("이산")}</option><option value="categorical">{t("범주")}</option></select></td>
                    <td><input className="input" style={{ width: 70 }} aria-label={`${c.column} ${t("단위")}`} value={c.unit} onChange={(e) => setCol(c.index, { unit: e.target.value, unit_options: [] })} disabled={c.role === "ignore"} /></td>
                    <td>{c.unit_options?.length > 1 ? (
                      <select className="select" aria-label={`${c.column} ${t("단위 변환")}`} value={c.convert_to || ""} onChange={(e) => setCol(c.index, { convert_to: e.target.value })}>
                        <option value="">{t("그대로")}</option>{c.unit_options.filter((u: string) => u !== c.unit).map((u: string) => <option key={u} value={u}>→ {u}</option>)}</select>
                    ) : <span className="small muted">—</span>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="row"><button className="btn" onClick={() => setStep("source")}>{t("이전")}</button>
            <button className="btn primary" onClick={saveMapping} disabled={busy || !imp.mapping.some((c: any) => c.role === "outcome")}>{t("설정 초안 만들기")}</button>
            {!imp.mapping.some((c: any) => c.role === "outcome") && <span className="small muted">{t("결과값 열을 하나 이상 지정하세요.")}</span>}</div>
        </section>
      )}

      {step === "config" && cfg && (
        <div className="opt-config-layout">
          <section className="card stack">
            {imp && <div className="notice">{imp.source_kind === "campaign" ? t("이전 캠페인의 설정을 복사했습니다. 필요하면 고친 뒤 다음으로 진행하세요.")
              : t("불러온 데이터로 초안을 채웠습니다: 변수 범위 = 데이터 최솟값–최댓값, 모든 행에서 같은 열 = 고정 조건. 결과값의 역할(목표·제약·관찰)과 방향은 직접 확인해 주세요.")}</div>}
            <ConfigEditor value={cfg} onChange={setCfg} />
          </section>
          <aside className="stack opt-config-side">
            <section className="card stack"><h2>{t("검증")}</h2><ValidationBox v={v} /></section>
            <div className="row">
              <button className="btn" onClick={() => setStep(imp ? (imp.source_kind === "campaign" ? "source" : "mapping") : "source")}>{t("이전")}</button>
              {imp ? <button className="btn primary" disabled={busy || !v || v.errors?.length > 0} onClick={doCheck}>{t("설정 확정 · 호환성 검사")}</button>
                : <button className="btn primary" disabled={busy || !v || v.errors?.length > 0} onClick={create}>{t("캠페인 만들기")}</button>}
            </div>
          </aside>
        </div>
      )}

      {step === "check" && check && (
        <section className="card stack">
          <h2>{t("호환성 검사 결과")}</h2>
          <div className="row" style={{ gap: 16 }}>
            <span><strong>{check.usable}</strong> {t("건 사용 가능")}</span>
            <span className="muted">{t("필요한 초기 실험 수 {{n}}", { n: check.n_init })}</span>
            {check.coverage && <span className={check.coverage.even ? "tag ok" : "tag warn"}>{t("가장 큰 빈 공간")} {check.coverage.largest_gap}</span>}
          </div>
          <div className={"notice" + (check.skip_initial ? "" : " warn")}>
            {check.skip_initial ? t("사용 가능한 실험이 초기 실험 수 이상이고 공간을 고르게 덮고 있어, 초기 설계를 건너뛰고 바로 다음 실험 제안으로 갈 수 있습니다.")
              : t("데이터가 부족하거나 빈 영역이 있습니다. 캠페인을 만든 뒤 ‘초기 설계’에서 기존 점에서 먼 곳을 우선해 부족한 수만큼 보충하세요.")}
            {check.coverage && <> {t(check.coverage.message)}</>}
          </div>
          <div className="table-wrap">
            <table className="table small">
              <thead><tr><th>{t("행")}</th><th>{t("판정")}</th><th>{t("조건")}</th><th>{t("결과값")}</th><th>{t("사유")}</th><th>{t("포함")}</th></tr></thead>
              <tbody>
                {check.rows.map((r: any) => {
                  const st = STATUS_KO[r.status] || [r.status, "neutral"];
                  const def = r.status !== "exclude";
                  const on = include[String(r.row)] ?? def;
                  return (
                    <tr key={r.row}>
                      <td>{r.row}</td><td><span className={"tag " + st[1]}>{t(st[0])}</span></td>
                      <td className="mono">{Object.entries(r.params).map(([k, x]) => `${k}=${x ?? "—"}`).join(", ")}</td>
                      <td className="mono">{Object.entries(r.outcomes).map(([k, x]) => `${k}=${x}`).join(", ")}</td>
                      <td>{[...r.reasons, ...r.issues].join(" · ") || "—"}</td>
                      <td><input type="checkbox" aria-label={t("{{r}}행 포함", { r: r.row })} checked={on} onChange={(e) => setInclude({ ...include, [String(r.row)]: e.target.checked })} /></td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <p className="small muted" style={{ margin: 0 }}>{t("고정 조건이 다른 행은 기본으로 제외되며, 직접 포함을 선택할 수 있습니다. 범위 밖 실험은 기록으로 보관하되 학습에서는 빠집니다. 같은 조건이 여러 번 있으면 반복 실험으로 보고 노이즈 추정에 씁니다.")}</p>
          <div className="row"><button className="btn" onClick={() => setStep("config")}>{t("이전")}</button>
            <button className="btn primary" disabled={busy} onClick={create}>{t("캠페인 만들기")}</button></div>
        </section>
      )}
    </>
  );
}
