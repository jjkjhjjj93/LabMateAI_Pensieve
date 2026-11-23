import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useSearchParams } from "react-router-dom";
import { api, ApiError, todayStr } from "../api";
import GibbsChart, { CurvePt } from "../components/charts/GibbsChart";
import SubstanceInput from "../components/SubstanceInput";
import { ThermoMissing, useThermoStatus } from "../components/ThermoStatus";
import { Empty, PageHead, Skeleton, Toast } from "../components/ui";
import { useApi, useToast } from "../hooks";
import { fmt, fmtP, fmtT, fromK, P_UNITS, PUnit, T_UNITS, toK, toPa, TUnit } from "../thermoUnits";

type Side = "reactant" | "product";
type Row = { id: number; side: Side; name: string; coef: string; phase: "g" | "l" | "s"; adv: boolean; pressure: string; Hf: string; S0: string; Cp: string };
type Issue = { level: "error" | "warning" | "info"; message: string; index?: number };
type Source = "thermo" | "gri30";
type Equilibrium = { scope: "reaction" | "all"; species: { name: string; ko: string; n0: number; n: number; x: number }[];
  conversion: Record<string, number>; n_total_initial: number; n_total: number };
type Result = {
  T: number; P: number; equation: string; source: Source; source_label: string; equilibrium: Equilibrium | null; extrapolated: boolean; dn_gas: number; pressure_term: number; spontaneous: boolean;
  standard: { T: number; dH: number; dS: number; dG: number };
  at_T: { dH: number; dS_std: number; dG_std: number; log10K: number; K: number | null };
  at_TP: { dH: number; dS: number; dG: number };
  equilibrium_T: { T: number; extrapolated: boolean }[]; curve: CurvePt[]; issues: Issue[];
  species: { index: number; name: string; name_ko: string; cas: string; formula: string; side: Side; coef: number; phase: string; pressure: number | null;
    Hf: number; S0: number; Hf_source: string; S0_source: string; Cp298: number | null; Cp_source: string | null }[];
};

let seq = 0;
const row = (side: Side, name = "", coef = "1", phase: Row["phase"] = "g"): Row =>
  ({ id: ++seq, side, name, coef, phase, adv: false, pressure: "", Hf: "", S0: "", Cp: "" });
const EXAMPLES: { label: string; T: string; tUnit: TUnit; P: string; rows: Row[]; gasOnly?: boolean }[] = [
  { label: "메탄올 합성", T: "250", tUnit: "C", P: "50", rows: [row("reactant", "이산화탄소"), row("reactant", "수소", "3"), row("product", "메탄올"), row("product", "물")] },
  { label: "암모니아 합성(하버)", T: "450", tUnit: "C", P: "200", rows: [row("reactant", "질소"), row("reactant", "수소", "3"), row("product", "암모니아", "2")] },
  { label: "메탄 연소", T: "25", tUnit: "C", P: "1", rows: [row("reactant", "메탄"), row("reactant", "산소", "2"), row("product", "이산화탄소"), row("product", "물", "2", "l")] },
  { label: "석회석 분해", gasOnly: false, T: "900", tUnit: "C", P: "1", rows: [row("reactant", "탄산칼슘", "1", "s"), row("product", "산화칼슘", "1", "s"), row("product", "이산화탄소")] },
  { label: "CuO 수소 환원", gasOnly: false, T: "250", tUnit: "C", P: "1", rows: [row("reactant", "산화구리", "1", "s"), row("reactant", "수소"), row("product", "구리", "1", "s"), row("product", "물")] },
];
const PH: [Row["phase"], string][] = [["g", "기체 (g)"], ["l", "액체 (l)"], ["s", "고체 (s)"]];

function Stat({ k, v, u, sub, hint }: { k: string; v: string; u?: string; sub?: string; hint?: string }) {
  return <div className="stat" title={hint}><div className="k">{k}</div><div className="v">{v}{u && <span className="u">{u}</span>}</div>{sub && <div className="sub">{sub}</div>}</div>;
}

export default function Reaction() {
  const { t } = useTranslation();
  const status = useThermoStatus();
  const projects = useApi<any[]>("/projects");
  const [params, setParams] = useSearchParams();
  const [rows, setRows] = useState<Row[]>(() => EXAMPLES[0].rows.map((r) => ({ ...r, id: ++seq })));
  const [T, setT] = useState("250");
  const [tUnit, setTUnit] = useState<TUnit>("C");
  const [P, setP] = useState("50");
  const [pUnit, setPUnit] = useState<PUnit>("bar");
  const [res, setRes] = useState<Result | null>(null);
  const [errs, setErrs] = useState<{ issues: Issue[]; suggestion: number[] | null } | null>(null);
  const [busy, setBusy] = useState(false);
  const [projectId, setProjectId] = useState("");
  const [source, setSource] = useState<Source>("thermo");
  const [eqScope, setEqScope] = useState<"" | "reaction" | "all">("");
  const [griList, setGriList] = useState<{ name: string; ko: string; stable: boolean }[]>([]);
  const cantera = status.data?.cantera;
  useEffect(() => {
    if (source === "gri30" && !griList.length) api.get("/materials/gri-species").then(setGriList).catch(() => undefined);
  }, [source, griList.length]);
  const switchSource = (s2: Source) => {
    setSource(s2); setRes(null); setErrs(null);
    if (s2 === "gri30") {
      const changed = rows.filter((r) => r.phase !== "g" && r.name.trim());
      if (changed.length) {
        setRows(rows.map((r) => ({ ...r, phase: "g" })));
        toast.show(t("GRI-Mech 3.0은 기체만 다루므로 {{n}}개 물질의 상을 기체로 바꿨습니다.", { n: changed.length }));
      }
    } else setEqScope("");
  };
  const toast = useToast();
  const resultRef = useRef<HTMLDivElement>(null);

  useEffect(() => {  // 물질정보 화면에서 넘어온 물질을 반응물로 추가
    const add = params.get("add");
    if (add) { setRows([row("reactant", add), row("product", "")]); setRes(null); }
    if (params.get("source") === "gri30") setSource("gri30");  // GRI-Mech 에만 있는 화학종(라디칼 등)
    if (add || params.get("source")) setParams({}, { replace: true });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const upd = (id: number, patch: Partial<Row>) => { setRows(rows.map((r) => (r.id === id ? { ...r, ...patch } : r))); };
  const num = (s: string) => (s.trim() === "" ? null : Number(s));
  const payload = () => ({
    T: toK(Number(T), tUnit), P: toPa(Number(P), pUnit), source, equilibrium: source === "gri30" && eqScope ? eqScope : null,
    species: rows.filter((r) => r.name.trim()).map((r) => ({
      name: r.name.trim(), coef: Number(r.coef), phase: r.phase, side: r.side,
      pressure: r.phase === "g" && num(r.pressure) !== null ? toPa(Number(r.pressure), pUnit) : null,
      Hf: r.adv && source === "thermo" ? num(r.Hf) : null, S0: r.adv && source === "thermo" ? num(r.S0) : null,
      Cp: r.adv && source === "thermo" ? num(r.Cp) : null,
    })),
  });
  const valid = () => {
    const pl = payload();
    if (!(Number.isFinite(pl.T) && pl.T > 0)) return t("온도를 확인하세요 (절대온도 0 K 초과).");
    if (!(Number.isFinite(pl.P) && pl.P > 0)) return t("압력은 0보다 커야 합니다.");
    if (pl.species.some((s) => !(s.coef > 0))) return t("계수는 0보다 커야 합니다.");
    if (!pl.species.some((s) => s.side === "reactant") || !pl.species.some((s) => s.side === "product")) return t("반응물과 생성물을 각각 하나 이상 입력하세요.");
    return null;
  };
  const calc = async () => {
    const v = valid();
    if (v) { setErrs({ issues: [{ level: "error", message: v }], suggestion: null }); setRes(null); return; }
    setBusy(true); setErrs(null);
    try {
      setRes(await api.post<Result>("/reactions/calculate", payload()));
      window.setTimeout(() => resultRef.current?.scrollIntoView({ behavior: "smooth", block: "start" }), 50);
    } catch (e: any) {
      setRes(null);
      if (e instanceof ApiError && e.status === 422 && e.detail?.issues) setErrs({ issues: e.detail.issues, suggestion: e.detail.suggestion ?? null });
      else setErrs({ issues: [{ level: "error", message: e.message }], suggestion: null });
    } finally { setBusy(false); }
  };
  const autoBalance = async () => {
    const pl = payload();
    if (pl.species.length < 2) return;
    setBusy(true);
    try {
      const r = await api.post<{ coefficients: number[] }>("/reactions/balance", { species: pl.species, source });
      applyCoefs(r.coefficients);
      toast.show(t("계수를 맞췄습니다."));
    } catch (e: any) {
      setErrs({ issues: e instanceof ApiError && e.detail?.issues ? e.detail.issues : [{ level: "error", message: e.message }], suggestion: null });
    } finally { setBusy(false); }
  };
  const applyCoefs = (c: number[]) => {
    let i = 0;
    setRows(rows.map((r) => (r.name.trim() ? { ...r, coef: String(c[i++]) } : r)));
    setErrs(null);
  };
  const loadExample = (ex: typeof EXAMPLES[number]) => {
    setRows(ex.rows.map((r) => ({ ...r, id: ++seq, phase: source === "gri30" ? "g" : r.phase }))); setT(ex.T); setTUnit(ex.tUnit); setP(ex.P); setPUnit("bar"); setRes(null); setErrs(null);
  };
  const changeT = (u: TUnit) => { if (T.trim()) setT(String(Number(fromK(toK(Number(T), tUnit), u).toFixed(2)))); setTUnit(u); };
  const changeP = (u: PUnit) => {
    const conv = (s: string) => (s.trim() ? String(Number((toPa(Number(s), pUnit) / P_UNITS.find((x) => x.v === u)!.pa).toPrecision(4))) : s);
    setP(conv(P)); setRows(rows.map((r) => ({ ...r, pressure: conv(r.pressure) }))); setPUnit(u);
  };

  const saveNote = async () => {
    if (!res || !projectId) return;
    const kj = (v: number) => fmt(v / 1000, 5).replace(/,/g, "");
    const lines = [
      `## 반응식`, `${res.equation}`, ``,
      `## 조건`, `- 온도: ${fmtT(res.T, tUnit)} (${fmt(res.T, 6)} K)`, `- 압력: ${fmtP(res.P, pUnit)}`, ``,
      `- 데이터 출처: ${res.source_label}`, ``,
      `## 결과`, `| 항목 | 값 |`, `|---|---|`,
      `| ΔH (T) | ${kj(res.at_TP.dH)} kJ/mol |`, `| ΔS (T, P) | ${fmt(res.at_TP.dS, 5)} J/(mol·K) |`, `| ΔG (T, P) | ${kj(res.at_TP.dG)} kJ/mol |`,
      `| ΔG° (T) | ${kj(res.at_T.dG_std)} kJ/mol |`, `| log₁₀K (T) | ${fmt(res.at_T.log10K, 4)} |`,
      `| ΔH° (298.15 K) | ${kj(res.standard.dH)} kJ/mol |`, `| ΔS° (298.15 K) | ${fmt(res.standard.dS, 5)} J/(mol·K) |`, `| ΔG° (298.15 K) | ${kj(res.standard.dG)} kJ/mol |`,
      ``, res.equilibrium_T.length ? `ΔG° = 0 이 되는 온도: ${res.equilibrium_T.map((c) => `${fmt(c.T, 5)} K${c.extrapolated ? "(외삽)" : ""}`).join(", ")}` : "",
      ...(res.equilibrium ? [``, `## 평형 조성 (Cantera, ${res.equilibrium.scope === "all" ? "GRI-Mech 53종 전체" : "반응식의 물질만"})`,
        `| 화학종 | 초기 (mol) | 평형 (mol) | 몰분율 |`, `|---|---|---|---|`,
        ...res.equilibrium.species.map((x) => `| ${x.name}${x.ko ? ` (${x.ko})` : ""} | ${fmt(x.n0, 4)} | ${fmt(x.n, 4)} | ${fmt(x.x, 4)} |`),
        ...Object.entries(res.equilibrium.conversion).map(([k, v]) => `- ${k} 전환율: ${fmt(v * 100, 3)} %`)] : []),
      ``, `## 물질 데이터`, `| 물질 | 상 | 계수 | ΔHf° (kJ/mol) | S° (J/(mol·K)) | 출처 |`, `|---|---|---|---|---|---|`,
      ...res.species.map((s) => `| ${s.name_ko || s.name} (${s.formula}) | ${s.phase} | ${s.side === "reactant" ? "-" : "+"}${s.coef} | ${kj(s.Hf)} | ${fmt(s.S0, 5)} | ${s.Hf_source} |`),
      ``, ...res.issues.filter((i) => i.level !== "error").map((i) => `> ${i.message}`),
      ``, `_PENSIEVE 반응정보에서 계산 (${res.source_label}, ${todayStr()})_`,
    ];
    try {
      const n = await api.post("/notes", {
        project_id: projectId ? Number(projectId) : null, title: `반응 계산: ${res.equation}`.slice(0, 300), note_date: todayStr(),
        tags: ["반응정보"], body_md: lines.join("\n"),
        structured: { conditions: [{ name: "온도", value: String(Number(res.T.toFixed(2))), unit: "K" }, { name: "압력", value: String(Number((res.P / 1e5).toPrecision(4))), unit: "bar" }],
          results: [{ name: "ΔH", value: kj(res.at_TP.dH), unit: "kJ/mol" }, { name: "ΔS", value: fmt(res.at_TP.dS, 5).replace(/,/g, ""), unit: "J/(mol·K)" },
            { name: "ΔG", value: kj(res.at_TP.dG), unit: "kJ/mol" }] },
      });
      toast.show(t("연구 노트에 저장했습니다. AI Q&A에서도 이 결과를 근거로 쓸 수 있습니다."));
      setLastNote({ id: n.id, project: projectId });
    } catch (e: any) { toast.show(e.message); }
  };
  const [lastNote, setLastNote] = useState<{ id: number; project: string } | null>(null);

  const side = (s: Side) => (
    <fieldset className="stack" style={{ border: 0, padding: 0, margin: 0, gap: 6 }}>
      <legend className="small" style={{ fontWeight: 600, marginBottom: 4 }}>{s === "reactant" ? t("반응물") : t("생성물")}</legend>
      {rows.filter((r) => r.side === s).map((r) => {
        const idx = rows.filter((x) => x.name.trim()).findIndex((x) => x.id === r.id);
        const rowIssues = errs?.issues.filter((i) => i.index === idx && idx >= 0) || [];
        return (
          <div key={r.id}>
            <div className="rx-row">
              <SubstanceInput value={r.name} onChange={(v) => upd(r.id, { name: v })} label={t("물질명")}
                placeholder={source === "gri30" ? t("GRI-Mech 화학종 (예: CH4, 메탄올, OH)") : t("물질명 (예: 수소, CO2)")}
                extra={source === "gri30" ? griList.map((g) => ({ value: g.name, label: g.ko })) : undefined} />
              <input className="input num" type="number" min="0" step="any" aria-label={t("계수")} title={t("계수")} value={r.coef} onChange={(e) => upd(r.id, { coef: e.target.value })} />
              <select className="select" aria-label={t("상")} value={r.phase} disabled={source === "gri30"}
                title={source === "gri30" ? t("GRI-Mech 3.0은 기체 데이터만 있습니다") : undefined}
                onChange={(e) => upd(r.id, { phase: e.target.value as Row["phase"] })}>
                {PH.map(([v, l]) => <option key={v} value={v}>{t(l)}</option>)}
              </select>
              <button type="button" className={"btn sm" + (r.adv ? " on" : "")} aria-pressed={r.adv} aria-expanded={r.adv} onClick={() => upd(r.id, { adv: !r.adv })}
                title={source === "gri30" ? t("분압 입력") : t("분압, 문헌값 직접 입력")}>{source === "gri30" ? t("분압") : t("직접 입력")}</button>
              <button type="button" className="icon-btn" aria-label={`${r.name || t("물질")} ${t("삭제")}`} onClick={() => setRows(rows.filter((x) => x.id !== r.id))}>✕</button>
            </div>
            {r.adv && (
              <div className="rx-adv">
                <label className="field"><span>{t("분압")} ({pUnit})</span><input className="input" type="number" min="0" step="any" disabled={r.phase !== "g"}
                  placeholder={r.phase === "g" ? t("비우면 전체 압력") : t("기체만")} value={r.pressure} onChange={(e) => upd(r.id, { pressure: e.target.value })} /></label>
                {source === "thermo" && <>
                <label className="field"><span>ΔHf° (kJ/mol)</span><input className="input" type="number" step="any" placeholder={t("데이터베이스 값")} value={r.Hf} onChange={(e) => upd(r.id, { Hf: e.target.value })} /></label>
                <label className="field"><span>S° (J/(mol·K))</span><input className="input" type="number" step="any" min="0" placeholder={t("데이터베이스 값")} value={r.S0} onChange={(e) => upd(r.id, { S0: e.target.value })} /></label>
                <label className="field"><span>Cp (J/(mol·K), {t("상수")})</span><input className="input" type="number" step="any" min="0" placeholder={t("데이터베이스 상관식")} value={r.Cp} onChange={(e) => upd(r.id, { Cp: e.target.value })} /></label>
                </>}
              </div>
            )}
            {rowIssues.map((i, k) => <p key={k} className="small" style={{ color: "var(--color-danger)", margin: "2px 0" }} role="alert">{i.message}</p>)}
          </div>
        );
      })}
      <button type="button" className="btn sm" style={{ alignSelf: "flex-start" }} onClick={() => setRows([...rows, row(s)])}>+ {s === "reactant" ? t("반응물 추가") : t("생성물 추가")}</button>
    </fieldset>
  );

  const generalErrs = errs?.issues.filter((i) => i.index === undefined) || [];
  const warnings = res?.issues.filter((i) => i.level === "warning") || [];
  const nameOf = (i?: number) => (i === undefined || !res ? "" : (res.species.find((s) => s.index === i)?.name_ko || res.species.find((s) => s.index === i)?.name || ""));

  return (
    <>
      <PageHead title={t("반응정보")} desc={t("반응물과 생성물, 온도·압력을 입력하면 반응 엔탈피·엔트로피·깁스 에너지와 평형상수를 계산합니다.")} />
      {status.loading ? <Skeleton /> : status.data && !status.data.available ? <ThermoMissing message={status.data.message} /> : (
        <div className="stack" style={{ gap: 24 }}>
          <section className="card stack" aria-label={t("반응 입력")}>
            <fieldset className="stack" style={{ border: 0, padding: 0, margin: 0, gap: 6 }}>
              <legend className="small" style={{ fontWeight: 600, marginBottom: 4 }}>{t("열역학 데이터 출처")}</legend>
              <div className="row" role="radiogroup">
                <label className={"btn" + (source === "thermo" ? " on" : "")}><input type="radio" className="sr-only" name="src" checked={source === "thermo"} onChange={() => switchSource("thermo")} />
                  thermo · chemicals <span className="small muted">{t("(약 7만 종, 기체·액체·고체)")}</span></label>
                <label className={"btn" + (source === "gri30" ? " on" : "")} title={cantera && !cantera.available ? cantera.message : undefined}
                  style={cantera && !cantera.available ? { opacity: 0.55, cursor: "not-allowed" } : undefined}>
                  <input type="radio" className="sr-only" name="src" checked={source === "gri30"} disabled={!cantera?.available} onChange={() => switchSource("gri30")} />
                  Cantera GRI-Mech 3.0 <span className="small muted">{t("(기체 {{n}}종, NASA 다항식)", { n: cantera?.species_count ?? 53 })}</span></label>
              </div>
              {cantera && !cantera.available && <p className="small muted">{cantera.message}</p>}
              {source === "gri30" && (
                <details className="small">
                  <summary className="muted" style={{ cursor: "pointer" }}>{t("GRI-Mech 3.0에 들어 있는 화학종 보기")} ({griList.length})</summary>
                  <p className="muted" style={{ margin: "6px 0" }}>{t("목록에 없는 물질은 계산하지 않고 ‘GRI-Mech 3.0에 없는 물질’이라고 알려줍니다. 라디칼·원자는 이름(OH, CH3 등)을 그대로 입력하세요.")}</p>
                  <div className="row" style={{ gap: 4 }}>{griList.map((g) => (
                    <span key={g.name} className={"tag " + (g.stable ? "" : "neutral")} title={g.ko}>{g.name}</span>))}</div>
                </details>
              )}
            </fieldset>
            <div className="row">
              <span className="small muted">{t("예시")}:</span>
              {EXAMPLES.map((ex) => {
                const off = source === "gri30" && ex.gasOnly === false;
                return <button key={ex.label} type="button" className="chip" disabled={off} style={off ? { opacity: 0.45, cursor: "not-allowed" } : undefined}
                  title={off ? t("고체가 포함되어 GRI-Mech 3.0으로는 계산할 수 없습니다") : undefined} onClick={() => loadExample(ex)}>{t(ex.label)}</button>;
              })}
            </div>
            <div className="two-col">{side("reactant")}{side("product")}</div>
            <div className="row" style={{ alignItems: "flex-end" }}>
              <label className="field"><span>{t("온도")}</span>
                <span className="row" style={{ flexWrap: "nowrap" }}><input className="input num" style={{ width: 110 }} type="number" step="any" value={T} onChange={(e) => setT(e.target.value)} />
                  <select className="select" aria-label={t("온도 단위")} value={tUnit} onChange={(e) => changeT(e.target.value as TUnit)}>{T_UNITS.map((u) => <option key={u.v} value={u.v}>{u.label}</option>)}</select></span></label>
              <label className="field"><span>{t("압력 (전체)")}</span>
                <span className="row" style={{ flexWrap: "nowrap" }}><input className="input num" style={{ width: 110 }} type="number" min="0" step="any" value={P} onChange={(e) => setP(e.target.value)} />
                  <select className="select" aria-label={t("압력 단위")} value={pUnit} onChange={(e) => changeP(e.target.value as PUnit)}>{P_UNITS.map((u) => <option key={u.v} value={u.v}>{u.label}</option>)}</select></span></label>
              <button className="btn primary" onClick={calc} disabled={busy}>{busy ? t("계산 중…") : t("계산")}</button>
              <button className="btn" onClick={autoBalance} disabled={busy}>{t("계수 자동 맞추기")}</button>
              {source === "gri30" && (
                <label className="field"><span>{t("평형 조성 (Cantera)")}</span>
                  <select className="select" value={eqScope} onChange={(e) => setEqScope(e.target.value as typeof eqScope)}>
                    <option value="">{t("계산 안 함")}</option>
                    <option value="reaction">{t("반응식의 물질만")}</option>
                    <option value="all">{t("GRI-Mech 53종 전체 (부반응 포함)")}</option>
                  </select></label>
              )}
            </div>
            <p className="small muted">{t("기체는 이상기체로 가정하고, 분압을 비우면 각 기체가 전체 압력에 있다고 봅니다. 고체·액체의 압력 효과는 무시합니다. 데이터베이스에 값이 없으면 ‘직접 입력’에 문헌값을 넣으세요.")}</p>
            {generalErrs.length > 0 && (
              <div className="notice danger" role="alert">
                {generalErrs.map((i, k) => <div key={k}>{i.message}</div>)}
                {errs?.suggestion && (
                  <div className="row" style={{ marginTop: 6 }}>{t("제안 계수")}: <strong className="num">{errs.suggestion.join(" : ")}</strong>
                    <button className="btn sm" onClick={() => applyCoefs(errs.suggestion!)}>{t("적용")}</button></div>
                )}
              </div>
            )}
          </section>

          <div ref={resultRef} />
          {busy && !res ? <div className="card"><Skeleton lines={8} /></div> : !res ? (
            !errs && <Empty title={t("반응을 입력하고 ‘계산’을 누르세요")}>{t("예시 반응을 불러와 바로 확인해 볼 수 있습니다. 처음 계산할 때는 데이터베이스를 불러오느라 몇 초 걸립니다.")}</Empty>
          ) : (
            <section className="card stack" aria-label={t("계산 결과")}>
              <div className="panel-title" style={{ marginBottom: 0 }}>
                <h2 className="num">{res.equation}</h2>
                <span className="row" style={{ gap: 6 }}>
                  <span className="tag info">{res.source_label}</span>
                  {res.extrapolated && <span className="tag warn">{t("열용량 외삽 포함")}</span>}
                </span>
              </div>
              <p className="small muted">{(["reactant", "product"] as Side[]).map((sd) => res.species.filter((x) => x.side === sd)
                .map((x) => `${Math.abs(x.coef - 1) < 1e-12 ? "" : fmt(x.coef, 4) + " "}${x.name_ko || x.name}(${x.phase})`).join(" + ")).join(" → ")}</p>
              <p className="small muted">{fmtT(res.T, tUnit)} · {fmtP(res.P, pUnit)} · Δn({t("기체")}) = {fmt(res.dn_gas, 4)}</p>
              <div className="stat-row">
                <Stat k={t("반응 엔탈피 ΔH")} v={fmt(res.at_TP.dH / 1e3, 5)} u="kJ/mol" />
                <Stat k={t("반응 엔트로피 ΔS")} v={fmt(res.at_TP.dS, 5)} u="J/(mol·K)" hint={t("입력한 압력(분압) 기준")} />
                <Stat k={t("깁스 에너지 ΔG")} v={fmt(res.at_TP.dG / 1e3, 5)} u="kJ/mol" hint={t("입력한 압력(분압) 기준")} />
                <Stat k={t("표준 ΔG° (이 온도)")} v={fmt(res.at_T.dG_std / 1e3, 5)} u="kJ/mol" />
                <Stat k={t("평형상수 K")} v={res.at_T.K !== null ? fmt(res.at_T.K, 3) : "—"} sub={`log₁₀K = ${fmt(res.at_T.log10K, 4)}`} />
              </div>
              <div className={"notice" + (res.spontaneous ? "" : " warn")}>
                {res.spontaneous ? t("ΔG < 0 — 이 조건에서 정반응이 열역학적으로 유리합니다.") : t("ΔG > 0 — 이 조건에서는 역반응이 열역학적으로 유리합니다.")}{" "}
                {res.at_TP.dH < 0 ? t("발열 반응입니다.") : t("흡열 반응입니다.")}{" "}
                {res.equilibrium_T.length > 0 && <>{t("ΔG° = 0 이 되는 온도")}: {res.equilibrium_T.map((c) => `${fmtT(c.T, tUnit, 4)}${c.extrapolated ? ` (${t("외삽")})` : ""}`).join(", ")}. </>}
                <span className="muted">{t("반응 속도(활성화 에너지)는 고려하지 않았습니다.")}</span>
              </div>
              <div className="row small muted">
                {t("표준 상태 (298.15 K, 1 bar)")}: ΔH° {fmt(res.standard.dH / 1e3, 5)} kJ/mol · ΔS° {fmt(res.standard.dS, 5)} J/(mol·K) · ΔG° {fmt(res.standard.dG / 1e3, 5)} kJ/mol
              </div>
              {warnings.length > 0 && (
                <div className="notice warn"><ul style={{ margin: 0, paddingLeft: 18 }}>
                  {warnings.map((w, i) => <li key={i}>{w.index !== undefined && <strong>{nameOf(w.index)}: </strong>}{w.message}</li>)}
                </ul></div>
              )}
              {res.equilibrium && <EquilibriumTable eq={res.equilibrium} />}
              <h3>{t("온도에 따른 깁스 에너지")}</h3>
              <GibbsChart curve={res.curve} T={res.T} tUnit={tUnit} showP={Math.abs(res.pressure_term) > 1e-9} crossings={res.equilibrium_T} />
              <h3>{t("물질 데이터")}</h3>
              <div className="table-wrap"><table className="table num">
                <thead><tr><th>{t("물질")}</th><th>{t("상")}</th><th>{t("계수")}</th><th>ΔHf° (kJ/mol)</th><th>S° (J/(mol·K))</th><th>Cp 298 K</th><th>{t("분압")}</th><th>{t("출처")}</th></tr></thead>
                <tbody>{res.species.map((s) => (
                  <tr key={s.index}>
                    <td>{s.name_ko || s.name} <span className="muted">{s.formula} · {s.cas}</span></td>
                    <td>{s.phase}</td><td>{s.side === "reactant" ? "−" : "+"}{fmt(s.coef, 4)}</td>
                    <td>{fmt(s.Hf / 1e3, 5)}</td><td>{fmt(s.S0, 4)}</td><td>{fmt(s.Cp298, 4)}</td>
                    <td>{s.pressure ? fmtP(s.pressure, pUnit, 3) : "—"}</td>
                    <td className="small muted">ΔHf°: {t(s.Hf_source)}<br />S°: {t(s.S0_source)}<br />Cp: {s.Cp_source ?? t("없음")}</td>
                  </tr>))}</tbody>
              </table></div>
              <div className="row">
                <label className="row small">{t("연구 노트로 저장")}:
                  <select className="select" value={projectId} onChange={(e) => setProjectId(e.target.value)} aria-label={t("저장할 프로젝트")}>
                    <option value="">{t("프로젝트 선택")}</option>
                    {(projects.data || []).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
                  </select></label>
                <button className="btn" onClick={saveNote} disabled={!projectId}>{t("노트로 저장")}</button>
                {projects.data && projects.data.length === 0 && <span className="small muted">{t("먼저")} <Link to="/notes?new=1">{t("프로젝트를 만드세요")}</Link>.</span>}
                {lastNote && lastNote.project && <Link className="small" to={`/notes?project=${lastNote.project}&note=${lastNote.id}`}>{t("저장한 노트 열기")}</Link>}
              </div>
              <p className="small muted">{t("ΔHf°와 S°는 298.15 K, 1 bar 기준 데이터베이스 값이며, 다른 온도는 각 물질의 열용량 상관식을 적분해 보정했습니다. 연구에 사용할 때는 원 데이터와 대조하세요.")}</p>
            </section>
          )}
        </div>
      )}
      <Toast msg={toast.msg} />
    </>
  );
}

function EquilibriumTable({ eq }: { eq: Equilibrium }) {
  const { t } = useTranslation();
  const max = Math.max(...eq.species.map((s) => s.x), 1e-12);
  return (
    <div className="stack" style={{ gap: 6 }}>
      <h3>{t("평형 조성")} <span className="small muted">— Cantera, {eq.scope === "all" ? t("GRI-Mech 53종 전체") : t("반응식의 물질만")}</span></h3>
      <div className="row small">{Object.entries(eq.conversion).map(([k, v]) => <span key={k} className="tag">{k} {t("전환율")} {fmt(v * 100, 3)} %</span>)}</div>
      <div className="table-wrap"><table className="table num">
        <thead><tr><th>{t("화학종")}</th><th>{t("초기 (mol)")}</th><th>{t("평형 (mol)")}</th><th style={{ width: "38%" }}>{t("몰분율")}</th></tr></thead>
        <tbody>{eq.species.map((s) => (
          <tr key={s.name}>
            <td>{s.name} <span className="muted">{s.ko}</span></td><td>{fmt(s.n0, 4)}</td><td>{fmt(s.n, 4)}</td>
            <td><div className="row" style={{ flexWrap: "nowrap", gap: 8 }}>
              <div style={{ flex: 1, height: 8, background: "var(--chart-grid)", borderRadius: 4 }} aria-hidden="true">
                <div style={{ width: `${(s.x / max) * 100}%`, height: 8, background: "var(--chart-series-1)", borderRadius: 4 }} /></div>
              <span style={{ minWidth: 64, textAlign: "right" }}>{fmt(s.x * 100, 3)} %</span></div></td>
          </tr>))}</tbody>
      </table></div>
      <p className="small muted">{t("반응물을 계수만큼(mol) 넣고 입력한 온도·전체 압력에서 깁스 에너지를 최소화한 이상기체 평형입니다. 고압에서는 비이상성 때문에 실제 평형과 차이가 날 수 있습니다.")}
        {eq.scope === "all" && " " + t("53종 전체를 허용하면 반응 속도상 생기지 않는 부산물(예: 메탄)이 열역학적으로 우세하게 나올 수 있습니다. 실제 공정의 선택성은 촉매·반응 속도가 결정합니다.")}</p>
    </div>
  );
}
