import { FormEvent, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useSearchParams } from "react-router-dom";
import { api, ApiError, qs } from "../api";
import PhaseDiagram, { Diagram } from "../components/charts/PhaseDiagram";
import SubstanceInput from "../components/SubstanceInput";
import { ThermoMissing, useThermoStatus } from "../components/ThermoStatus";
import { Empty, ErrorNote, PageHead, Skeleton } from "../components/ui";
import { fmt, fmtP, fmtT, fromK, P_UNITS, PUnit, T_UNITS, toK, toPa, TUnit } from "../thermoUnits";

type Substance = {
  cas: string; name: string; name_ko: string; iupac_name: string; formula: string; mw: number | null; synonyms: string[];
  coolprop_fluid: string | null;
  gri?: { available: boolean; included?: boolean; message?: string; name?: string; ko?: string; T_min?: number; T_max?: number; reference?: string;
    rows?: { T: number; H: number; S: number; Cp: number }[] };
  properties: null | { Tm: number | null; Tb: number | null; Tt: number | null; Pt: number | null; Tc: number | null; Pc: number | null;
    omega: number | null; Hfus: number | null; Hvap_Tb: number | null; Hf: Record<string, number | null>; S0: Record<string, number | null> };
  phase_diagram: Diagram;
};
const EXAMPLES = ["물", "이산화탄소", "메탄올", "암모니아", "질소", "톨루엔"];
const PHASE_TAG: Record<string, string> = { solid: "info", liquid: "", gas: "neutral", supercritical: "warn", unknown: "neutral" };

export default function Materials() {
  const { t } = useTranslation();
  const status = useThermoStatus();
  const [params, setParams] = useSearchParams();
  const [q, setQ] = useState(params.get("q") || "");
  const [data, setData] = useState<Substance | null>(null);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<{ message: string; suggestions?: { ko: string }[] } | null>(null);
  const [tUnit, setTUnit] = useState<TUnit>("C");
  const [pUnit, setPUnit] = useState<PUnit>("bar");
  const [cond, setCond] = useState({ T: "25", P: "1" });
  const [phase, setPhase] = useState<{ T: number; P: number; phase: string; label: string; note: string } | null>(null);

  const load = async (query: string) => {
    if (!query.trim()) return;
    setLoading(true); setErr(null); setPhase(null);
    try {
      const d = await api.get<Substance>(`/materials/substance${qs({ q: query.trim() })}`);
      setData(d);
      setParams({ q: query.trim() }, { replace: true });
    } catch (e: any) {
      setData(null);
      setErr(e instanceof ApiError && e.detail && typeof e.detail === "object" ? e.detail : { message: e.message });
    } finally { setLoading(false); }
  };
  useEffect(() => { const q0 = params.get("q"); if (q0 && status.data?.available) load(q0); /* 처음 한 번 */ // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [status.data?.available]);

  const judge = async (TK: number, PPa: number) => {
    if (!data || !(TK > 0) || !(PPa > 0)) return;
    try {
      const r = await api.get<{ phase: string; label: string; note: string }>(`/materials/phase${qs({ cas: data.cas, T: TK, P: PPa })}`);
      setPhase({ T: TK, P: PPa, ...r });
    }
    catch (e: any) { setErr({ message: e.message }); }
  };
  const submitCond = (e: FormEvent) => { e.preventDefault(); judge(toK(Number(cond.T), tUnit), toPa(Number(cond.P), pUnit)); };
  const pick = (TK: number, PPa: number) => {
    setCond({ T: fmt(fromK(TK, tUnit), 4).replace(/,/g, ""), P: String(Number((PPa / P_UNITS.find((u) => u.v === pUnit)!.pa).toPrecision(3))) });
    judge(TK, PPa);
  };
  // 단위를 바꾸면 입력값도 같은 물리량으로 바꿔 준다
  const changeT = (u: TUnit) => { const k = toK(Number(cond.T), tUnit); setCond({ ...cond, T: String(Number(fromK(k, u).toFixed(2))) }); setTUnit(u); };
  const changeP = (u: PUnit) => { const pa = toPa(Number(cond.P), pUnit); setCond({ ...cond, P: String(Number((pa / P_UNITS.find((x) => x.v === u)!.pa).toPrecision(4))) }); setPUnit(u); };

  const p = data?.properties;
  const kJ = (v: number | null | undefined) => (v === null || v === undefined ? "—" : `${fmt(v / 1000, 5)} kJ/mol`);
  const S = (v: number | null | undefined) => (v === null || v === undefined ? "—" : `${fmt(v, 4)} J/(mol·K)`);

  return (
    <>
      <PageHead title={t("물질정보")} desc={t("물질의 기본 물성과 압력–온도 상평형도를 보여줍니다. 오픈소스 열역학 데이터베이스(thermo·chemicals·CoolProp)를 사용하며 API 키가 필요 없습니다.")} />
      {status.loading ? <Skeleton /> : status.data && !status.data.available ? <ThermoMissing message={status.data.message} /> : (<>
        <form className="card row" style={{ marginBottom: 16 }} onSubmit={(e) => { e.preventDefault(); load(q); }}>
          <div className="grow" style={{ minWidth: 220 }}>
            <SubstanceInput id="mat-q" value={q} onChange={setQ} label={t("물질명")} placeholder={t("물질명, CAS 번호, 화학식 (예: 물, carbon dioxide, 67-56-1, CH3OH)")} />
          </div>
          <button className="btn primary" disabled={loading || !q.trim()}>{t("조회")}</button>
          <div className="row" style={{ gap: 4 }}>
            <span className="small muted">{t("예시")}:</span>
            {EXAMPLES.map((x) => <button type="button" key={x} className="chip" onClick={() => { setQ(x); load(x); }}>{x}</button>)}
          </div>
        </form>
        {err && (
          <div className="notice warn" role="alert" style={{ marginBottom: 16 }}>{err.message}
            {err.suggestions && err.suggestions.length > 0 && (
              <div className="row" style={{ marginTop: 6 }}>{t("혹시 이 물질인가요?")}
                {err.suggestions.map((s) => <button key={s.ko} className="chip" onClick={() => { setQ(s.ko); load(s.ko); }}>{s.ko}</button>)}</div>
            )}
          </div>
        )}
        {loading ? <div className="materials-grid"><div className="card"><Skeleton lines={10} /></div><div className="card"><Skeleton lines={12} height={22} /></div></div> :
          !data ? (!err && <Empty title={t("물질을 검색하세요")}>{t("한국어 이름(물, 메탄올 등), 영문 이름, CAS 번호, 화학식으로 찾을 수 있습니다. 처음 조회할 때는 데이터베이스를 불러오느라 몇 초 걸립니다.")}</Empty>) : (
            <div className="materials-grid">
              <section className="card stack" aria-label={t("물성")}>
                <div>
                  <h2>{data.name_ko ? `${data.name_ko} (${data.name})` : data.name}</h2>
                  <p className="small muted">{data.cas ? `CAS ${data.cas} · ` : ""}{data.formula}{data.mw ? ` · ${fmt(data.mw, 6)} g/mol` : ""}</p>
                  {data.coolprop_fluid && <span className="tag ok" style={{ marginTop: 6 }}>{t("CoolProp 상태방정식 지원")}</span>}
                </div>
                <div className="row">
                  {data.cas && <Link className="btn sm" to={`/safety?q=${encodeURIComponent(data.cas)}`}>{t("MSDS 조회")}</Link>}
                  <Link className="btn sm" to={`/materials/reaction?add=${encodeURIComponent(data.properties ? (data.name_ko || data.name) : data.name)}${data.properties ? "" : "&source=gri30"}`}>{t("반응정보에서 사용")}</Link>
                </div>
                {p && <table className="table prop-table num">
                  <tbody>
                    <tr><th>{t("녹는점")}</th><td>{fmtT(p!.Tm, tUnit)}</td></tr>
                    <tr><th>{t("끓는점 (1 atm)")}</th><td>{fmtT(p!.Tb, tUnit)}</td></tr>
                    <tr><th>{t("삼중점")}</th><td>{p!.Tt ? <>{fmtT(p!.Tt, tUnit)}<br />{fmtP(p!.Pt, pUnit)}</> : "—"}</td></tr>
                    <tr><th>{t("임계점")}</th><td>{p!.Tc ? <>{fmtT(p!.Tc, tUnit)}<br />{fmtP(p!.Pc, pUnit)}</> : "—"}</td></tr>
                    <tr><th>{t("이심인자 ω")}</th><td>{fmt(p!.omega, 4)}</td></tr>
                    <tr><th>{t("융해열")}</th><td>{kJ(p!.Hfus)}</td></tr>
                    <tr><th>{t("증발열 (끓는점)")}</th><td>{kJ(p!.Hvap_Tb)}</td></tr>
                    <tr><th>ΔHf° ({t("기체")} / {t("액체")} / {t("고체")})</th><td>{kJ(p!.Hf.g)}<br />{kJ(p!.Hf.l)}<br />{kJ(p!.Hf.s)}</td></tr>
                    <tr><th>S° ({t("기체")} / {t("액체")} / {t("고체")})</th><td>{S(p!.S0.g)}<br />{S(p!.S0.l)}<br />{S(p!.S0.s)}</td></tr>
                  </tbody>
                </table>}
                <GriBlock g={data.gri} tUnit={tUnit} />
                <p className="small muted">{t("표준생성엔탈피(ΔHf°)와 표준엔트로피(S°)는 298.15 K, 1 bar 기준입니다. ‘—’는 데이터베이스에 값이 없는 항목입니다.")}</p>
                {data.synonyms.length > 0 && <p className="small muted">{t("다른 이름")}: {data.synonyms.slice(0, 6).join(", ")}</p>}
              </section>
              <section className="card stack" aria-label={t("상평형도")}>
                <div className="panel-title" style={{ marginBottom: 0 }}>
                  <h2>{t("상평형도 (P–T)")}</h2>
                  <div className="row">
                    <label className="row small muted">{t("온도")}
                      <select className="select" value={tUnit} onChange={(e) => changeT(e.target.value as TUnit)}>{T_UNITS.map((u) => <option key={u.v} value={u.v}>{u.label}</option>)}</select></label>
                    <label className="row small muted">{t("압력")}
                      <select className="select" value={pUnit} onChange={(e) => changeP(e.target.value as PUnit)}>{P_UNITS.map((u) => <option key={u.v} value={u.v}>{u.label}</option>)}</select></label>
                  </div>
                </div>
                {!data.phase_diagram.available ? (
                  <Empty title={t("상평형도를 그릴 데이터가 없습니다")}>{data.phase_diagram.notes.join(" ")}</Empty>
                ) : (<>
                  <form className="row" onSubmit={submitCond}>
                    <span className="small muted">{t("조건의 상 판정")}:</span>
                    <label className="row small">{t("온도")}<input className="input" style={{ width: 96 }} type="number" step="any" value={cond.T} onChange={(e) => setCond({ ...cond, T: e.target.value })} />{tUnit === "C" ? "°C" : "K"}</label>
                    <label className="row small">{t("압력")}<input className="input" style={{ width: 110 }} type="number" step="any" min="0" value={cond.P} onChange={(e) => setCond({ ...cond, P: e.target.value })} />{pUnit}</label>
                    <button className="btn sm primary">{t("판정")}</button>
                    {phase && <span className={"tag " + (PHASE_TAG[phase.phase] ?? "")} role="status">{fmtT(phase.T, tUnit, 4)}, {fmtP(phase.P, pUnit, 3)} → <strong>{t(phase.label)}</strong></span>}
                  </form>
                  {phase?.note && <p className="small muted">{phase.note}</p>}
                  <PhaseDiagram d={data.phase_diagram} tUnit={tUnit} pUnit={pUnit} onPick={pick}
                    mark={phase ? { T: phase.T, P: phase.P, label: `${t("내 조건")}: ${t(phase.label)}` } : null} />
                </>)}
                <ul className="small muted" style={{ margin: 0, paddingLeft: 18 }}>
                  {data.phase_diagram.series.map((s) => <li key={s.key}>{t(s.label)}: {s.source}</li>)}
                  {data.phase_diagram.notes.map((n, i) => <li key={i}>{n}</li>)}
                  <li>{t("순수 물질의 평형 상태 기준입니다. 혼합물이나 준안정 상태(과냉각 등)는 반영하지 않습니다.")}</li>
                </ul>
              </section>
            </div>
          )}
        {status.error && <ErrorNote message={status.error} onRetry={status.reload} />}
      </>)}
    </>
  );
}

function GriBlock({ g, tUnit }: { g: Substance["gri"]; tUnit: TUnit }) {
  const { t } = useTranslation();
  if (!g) return null;
  return (
    <div className="stack" style={{ gap: 6 }}>
      <h3>GRI-Mech 3.0 <span className="small muted">(Cantera)</span></h3>
      {!g.available ? <p className="small muted">{g.message}</p> : !g.included ? <div className="notice">{g.message}</div> : (<>
        <p className="small muted">{t("포함됨")}: <strong>{g.name}</strong> {g.ko && `(${g.ko})`} · {t("기체")} · {t("다항식 범위")} {fmt(g.T_min!, 4)}–{fmt(g.T_max!, 4)} K</p>
        <table className="table num">
          <thead><tr><th>{t("온도")}</th><th>Cp° (J/(mol·K))</th><th>H° (kJ/mol)</th><th>S° (J/(mol·K))</th></tr></thead>
          <tbody>{g.rows!.map((r) => <tr key={r.T}><td>{fmt(r.T, 5)} K{tUnit === "C" && <span className="muted"> ({fmt(r.T - 273.15, 4)} °C)</span>}</td><td>{fmt(r.Cp, 4)}</td><td>{fmt(r.H / 1000, 5)}</td><td>{fmt(r.S, 5)}</td></tr>)}</tbody>
        </table>
        <p className="small muted">{t("H°는 생성엔탈피 기준(298.15 K에서 ΔHf°), S°는 1 bar 기준으로 변환한 값입니다.")} {g.reference}</p>
      </>)}
    </div>
  );
}
