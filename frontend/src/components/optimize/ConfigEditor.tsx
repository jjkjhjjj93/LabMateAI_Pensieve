import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { api } from "../../api";

// 캠페인 설정(모듈 1) 편집기: 폼과 YAML/JSON 두 방식. 입력하는 동안 서버 검증(모듈 2)을 바로 보여준다.

export type EParam = { name: string; type: string; lo: string; hi: string; values: string; unit: string; scale: string; step: string; change_cost: string };
export type EOut = { name: string; role: string; direction: string; op: string; th: string; ref: string; lo: string; hi: string; transform: string; unit: string };
export type EFixed = { name: string; value: string; unit: string };
export type EState = { campaign: string; description: string; parameters: EParam[]; fixed: EFixed[]; outcomes: EOut[]; constraints: string[]; forbidden: any[];
  budget: { total_runs: string; initial_runs: string; batch_size: string; replicates: string; reference_every: string; max_high_cost_changes: string; new_level_ratio: string; stall_rounds: string } };

const s = (v: any) => (v === undefined || v === null ? "" : String(v));

export function fromConfig(c: any): EState {
  const b = c.budget || {};
  return {
    campaign: s(c.campaign), description: s(c.description),
    parameters: (c.parameters || []).map((p: any) => ({
      name: s(p.name), type: p.type || "continuous", lo: s(p.bounds?.[0]), hi: s(p.bounds?.[1]), values: (p.values || []).join(", "),
      unit: s(p.unit), scale: p.scale || "linear", step: s(p.step), change_cost: p.change_cost || "low" })),
    fixed: (c.fixed || []).map((f: any) => ({ name: s(f.name), value: s(f.value), unit: s(f.unit) })),
    outcomes: (c.outcomes || []).map((o: any) => {
      const th = typeof o.threshold === "string" ? /^\s*(>=|<=|≥|≤)\s*(.+)$/.exec(o.threshold) : null;
      return { name: s(o.name), role: o.role || "objective", direction: o.direction || "maximize",
        op: o.threshold?.op || (th ? th[1].replace("≥", ">=").replace("≤", "<=") : ">="), th: s(o.threshold?.value ?? (th ? th[2] : "")),
        ref: s(o.reference_point), lo: s(o.bounds?.[0]), hi: s(o.bounds?.[1]), transform: o.transform || "none", unit: s(o.unit) };
    }),
    constraints: [...(c.parameter_constraints || [])], forbidden: c.forbidden || [],
    budget: { total_runs: s(b.total_runs ?? 30), initial_runs: s(b.initial_runs ?? "auto"), batch_size: s(b.batch_size ?? 4), replicates: s(b.replicates ?? 2),
      reference_every: s(b.reference_every ?? 0), max_high_cost_changes: s(b.max_high_cost_changes ?? 4), new_level_ratio: s(b.new_level_ratio ?? 1.5),
      stall_rounds: s(b.stall_rounds ?? 3) },
  };
}

const num = (v: string) => (v.trim() === "" || isNaN(Number(v)) ? v.trim() || undefined : Number(v));

export function toConfig(e: EState): any {
  return {
    campaign: e.campaign, description: e.description,
    parameters: e.parameters.filter((p) => p.name.trim()).map((p) => {
      const o: any = { name: p.name.trim(), type: p.type, unit: p.unit, scale: p.scale, change_cost: p.change_cost };
      if (p.type === "continuous" || p.type === "integer") o.bounds = [num(p.lo), num(p.hi)];
      else o.values = p.values.split(/[,;\n]/).map((x) => x.trim()).filter(Boolean).map((x) => (p.type === "discrete" ? num(x) : x));
      if (p.step.trim()) o.step = num(p.step);
      return o;
    }),
    fixed: e.fixed.filter((f) => f.name.trim()).map((f) => ({ name: f.name.trim(), value: num(f.value) ?? "", unit: f.unit })),
    outcomes: e.outcomes.filter((o) => o.name.trim()).map((o) => {
      const r: any = { name: o.name.trim(), role: o.role, unit: o.unit, transform: o.transform };
      if (o.role === "objective") r.direction = o.direction;
      if (o.role === "constraint" && o.th.trim()) r.threshold = `${o.op} ${o.th.trim()}`;
      if (o.role === "objective" && o.ref.trim()) r.reference_point = num(o.ref);
      if (o.lo.trim() && o.hi.trim()) r.bounds = [num(o.lo), num(o.hi)];
      return r;
    }),
    parameter_constraints: e.constraints.map((c) => c.trim()).filter(Boolean), forbidden: e.forbidden,
    budget: { total_runs: num(e.budget.total_runs), initial_runs: e.budget.initial_runs.trim() === "auto" || !e.budget.initial_runs.trim() ? "auto" : num(e.budget.initial_runs),
      batch_size: num(e.budget.batch_size), replicates: num(e.budget.replicates), reference_every: num(e.budget.reference_every),
      max_high_cost_changes: num(e.budget.max_high_cost_changes), new_level_ratio: num(e.budget.new_level_ratio), stall_rounds: num(e.budget.stall_rounds) },
  };
}

const blankP = (): EParam => ({ name: "", type: "continuous", lo: "", hi: "", values: "", unit: "", scale: "linear", step: "", change_cost: "low" });
const blankO = (): EOut => ({ name: "", role: "objective", direction: "maximize", op: ">=", th: "", ref: "", lo: "", hi: "", transform: "none", unit: "" });

export function useValidation(cfg: any) {
  const [v, setV] = useState<any>(null);
  const key = JSON.stringify(cfg);
  useEffect(() => {
    const id = window.setTimeout(async () => {
      try { setV(await api.post("/optimize/validate", { config: cfg })); } catch (e: any) { setV({ errors: [e.message], warnings: [], info: {} }); }
    }, 450);
    return () => window.clearTimeout(id);
  }, [key]); // eslint-disable-line react-hooks/exhaustive-deps
  return v;
}

export function ValidationBox({ v }: { v: any }) {
  const { t } = useTranslation();
  if (!v) return <p className="small muted">{t("설정을 검사하는 중…")}</p>;
  return (
    <div className="stack" style={{ gap: 6 }} aria-live="polite">
      {v.errors?.length > 0 ? (
        <div className="notice danger" role="alert"><strong>{t("진행할 수 없는 오류")}</strong><ul className="tight">{v.errors.map((e: string) => <li key={e}>{e}</li>)}</ul></div>
      ) : <div className="notice ok-notice">✓ {t("설정에 오류가 없습니다")}{v.info?.n_init ? ` · ${t("탐색 변수 {{d}}개 · 초기 실험 {{n}}회(자동 계산) + 반복점", { d: v.info.d, n: v.info.n_init })}` : ""}</div>}
      {v.warnings?.length > 0 && <div className="notice warn"><strong>{t("경고")}</strong><ul className="tight">{v.warnings.map((e: string) => <li key={e}>{e}</li>)}</ul></div>}
    </div>
  );
}

export default function ConfigEditor({ value, onChange, locked }: { value: EState; onChange: (e: EState) => void; locked?: boolean }) {
  const { t } = useTranslation();
  const [mode, setMode] = useState<"form" | "text">("form");
  const [text, setText] = useState("");
  const [textErr, setTextErr] = useState<string | null>(null);
  const set = (patch: Partial<EState>) => onChange({ ...value, ...patch });
  const setP = (i: number, patch: Partial<EParam>) => set({ parameters: value.parameters.map((p, j) => (j === i ? { ...p, ...patch } : p)) });
  const setO = (i: number, patch: Partial<EOut>) => set({ outcomes: value.outcomes.map((p, j) => (j === i ? { ...p, ...patch } : p)) });
  const setF = (i: number, patch: Partial<EFixed>) => set({ fixed: value.fixed.map((p, j) => (j === i ? { ...p, ...patch } : p)) });
  const setB = (k: keyof EState["budget"], v: string) => set({ budget: { ...value.budget, [k]: v } });

  const openText = () => { setText(JSON.stringify(toConfig(value), null, 2)); setTextErr(null); setMode("text"); };
  const applyText = async () => {
    try {
      const r = await api.post("/optimize/validate", { text });
      if (!r.config) { setTextErr(r.errors.join(" / ")); return; }
      onChange(fromConfig(r.config)); setMode("form"); setTextErr(null);
    } catch (e: any) { setTextErr(e.message); }
  };

  return (
    <div className="stack cfg-editor">
      <div className="row" role="tablist" aria-label={t("설정 입력 방식")}>
        <button type="button" role="tab" aria-selected={mode === "form"} className={"btn sm" + (mode === "form" ? " on" : "")} onClick={() => setMode("form")}>{t("입력 폼")}</button>
        <button type="button" role="tab" aria-selected={mode === "text"} className={"btn sm" + (mode === "text" ? " on" : "")} onClick={openText}>{t("YAML/JSON 가져오기·편집")}</button>
      </div>
      {mode === "text" ? (
        <div className="stack">
          <p className="small muted" style={{ margin: 0 }}>{t("사양 문서 1.7절 형식의 YAML 또는 JSON을 붙여 넣고 ‘적용’을 누르세요.")}</p>
          <textarea className="textarea mono" rows={18} value={text} onChange={(e) => setText(e.target.value)} spellCheck={false} aria-label="YAML/JSON" />
          {textErr && <div className="notice danger" role="alert">{textErr}</div>}
          <div className="row"><button type="button" className="btn primary" onClick={applyText}>{t("적용")}</button><button type="button" className="btn" onClick={() => setMode("form")}>{t("취소")}</button></div>
        </div>
      ) : (
        <>
          <div className="cfg-grid2">
            <label className="field"><span>{t("캠페인 이름")}</span><input className="input" value={value.campaign} onChange={(e) => set({ campaign: e.target.value })} /></label>
            <label className="field"><span>{t("설명 (선택)")}</span><input className="input" value={value.description} onChange={(e) => set({ description: e.target.value })} /></label>
          </div>

          <section className="cfg-section">
            <h3>{t("1. 변수")} <span className="small muted">{t("탐색할 실험 조건")}</span></h3>
            <div className="table-wrap" style={{ maxHeight: "none" }}>
              <table className="table cfg-table">
                <colgroup><col style={{ width: "18%" }} /><col style={{ width: "17%" }} /><col style={{ width: "23%" }} /><col style={{ width: "9%" }} /><col style={{ width: "10%" }} /><col style={{ width: "9%" }} /><col style={{ width: "10%" }} /><col style={{ width: 40 }} /></colgroup>
                <thead><tr><th>{t("이름")}</th><th>{t("종류")}</th><th>{t("범위 또는 값 목록")}</th><th>{t("단위")}</th><th>{t("스케일")}</th><th title={t("장비 분해능: 제안값을 이 단위로 반올림")}>step</th><th title={t("바꾸기 어려운 변수(재합성, 장비 교체 등)")}>{t("변경 비용")}</th><th /></tr></thead>
                <tbody>
                  {value.parameters.map((p, i) => (
                    <tr key={i}>
                      <td><input className="input" aria-label={t("변수 이름")} value={p.name} onChange={(e) => setP(i, { name: e.target.value })} disabled={locked} /></td>
                      <td><select className="select" aria-label={t("종류")} value={p.type} onChange={(e) => setP(i, { type: e.target.value })}>
                        <option value="continuous">{t("연속")}</option><option value="integer">{t("정수")}</option>
                        <option value="discrete">{t("이산(순서 있는 수준)")}</option><option value="categorical">{t("범주(순서 없음)")}</option></select></td>
                      <td>{p.type === "continuous" || p.type === "integer" ? (
                        <span className="cfg-pair">
                          <input className="input" aria-label={t("하한")} placeholder={t("하한")} value={p.lo} onChange={(e) => setP(i, { lo: e.target.value })} /><span aria-hidden="true">–</span>
                          <input className="input" aria-label={t("상한")} placeholder={t("상한")} value={p.hi} onChange={(e) => setP(i, { hi: e.target.value })} /></span>
                      ) : <input className="input" aria-label={t("값 목록")} placeholder={p.type === "discrete" ? "10, 20, 30" : "A, B, C"} value={p.values} onChange={(e) => setP(i, { values: e.target.value })} />}</td>
                      <td><input className="input" aria-label={t("단위")} value={p.unit} onChange={(e) => setP(i, { unit: e.target.value })} /></td>
                      <td><select className="select" aria-label={t("스케일")} value={p.scale} onChange={(e) => setP(i, { scale: e.target.value })} disabled={p.type === "categorical"}>
                        <option value="linear">linear</option><option value="log">log</option></select></td>
                      <td><input className="input" aria-label="step" value={p.step} onChange={(e) => setP(i, { step: e.target.value })} disabled={p.type === "categorical"} /></td>
                      <td><select className="select" aria-label={t("변경 비용")} value={p.change_cost} onChange={(e) => setP(i, { change_cost: e.target.value })}>
                        <option value="low">{t("낮음")}</option><option value="high">{t("높음")}</option></select></td>
                      <td><button type="button" className="icon-btn" aria-label={t("행 삭제")} onClick={() => set({ parameters: value.parameters.filter((_, j) => j !== i) })} disabled={locked}>✕</button></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {!locked && <button type="button" className="btn sm cfg-add" onClick={() => set({ parameters: [...value.parameters, blankP()] })}>+ {t("변수 추가")}</button>}
          </section>

          <section className="cfg-section">
            <h3>{t("2. 고정 조건")} <span className="small muted">{t("탐색하지 않고 기록만(이전 데이터 호환성 검사에 사용)")}</span></h3>
            {value.fixed.length > 0 && (
              <div className="table-wrap" style={{ maxHeight: "none" }}>
                <table className="table cfg-table cfg-narrow">
                  <colgroup><col style={{ width: "40%" }} /><col style={{ width: "35%" }} /><col style={{ width: "25%" }} /><col style={{ width: 40 }} /></colgroup>
                  <thead><tr><th>{t("이름")}</th><th>{t("값")}</th><th>{t("단위")}</th><th /></tr></thead>
                  <tbody>{value.fixed.map((f, i) => (
                    <tr key={i}>
                      <td><input className="input" aria-label={t("고정 조건 이름")} value={f.name} onChange={(e) => setF(i, { name: e.target.value })} /></td>
                      <td><input className="input" aria-label={t("값")} value={f.value} onChange={(e) => setF(i, { value: e.target.value })} /></td>
                      <td><input className="input" aria-label={t("단위")} value={f.unit} onChange={(e) => setF(i, { unit: e.target.value })} /></td>
                      <td><button type="button" className="icon-btn" aria-label={t("행 삭제")} onClick={() => set({ fixed: value.fixed.filter((_, j) => j !== i) })}>✕</button></td>
                    </tr>))}</tbody>
                </table>
              </div>
            )}
            <button type="button" className="btn sm cfg-add" onClick={() => set({ fixed: [...value.fixed, { name: "", value: "", unit: "" }] })}>+ {t("고정 조건 추가")}</button>
          </section>

          <section className="cfg-section">
            <h3>{t("3. 결과값")} <span className="small muted">{t("목표(objective) · 제약(constraint) · 관찰(observe)")}</span></h3>
            <div className="table-wrap" style={{ maxHeight: "none" }}>
              <table className="table cfg-table">
                <colgroup><col style={{ width: "20%" }} /><col style={{ width: "11%" }} /><col style={{ width: "18%" }} /><col style={{ width: "10%" }} /><col style={{ width: "19%" }} /><col style={{ width: "10%" }} /><col style={{ width: "9%" }} /><col style={{ width: 40 }} /></colgroup>
                <thead><tr><th>{t("이름")}</th><th>{t("역할")}</th><th>{t("방향 / 경계")}</th><th title={t("다목적일 때 hypervolume 기준점 = 받아들일 수 있는 최저 성능")}>{t("기준점")}</th><th title={t("물리적 범위(입력 검증·logit 변환에 사용)")}>{t("허용 범위")}</th><th>{t("변환")}</th><th>{t("단위")}</th><th /></tr></thead>
                <tbody>
                  {value.outcomes.map((o, i) => (
                    <tr key={i}>
                      <td><input className="input" aria-label={t("결과값 이름")} value={o.name} onChange={(e) => setO(i, { name: e.target.value })} /></td>
                      <td><select className="select" aria-label={t("역할")} value={o.role} onChange={(e) => setO(i, { role: e.target.value })}>
                        <option value="objective">{t("목표")}</option><option value="constraint">{t("제약")}</option><option value="observe">{t("관찰")}</option></select></td>
                      <td>{o.role === "objective" ? (
                        <select className="select" aria-label={t("방향")} value={o.direction} onChange={(e) => setO(i, { direction: e.target.value })}>
                          <option value="maximize">{t("최대화")}</option><option value="minimize">{t("최소화")}</option></select>
                      ) : o.role === "constraint" ? (
                        <span className="cfg-pair op">
                          <select className="select" aria-label={t("연산자")} value={o.op} onChange={(e) => setO(i, { op: e.target.value })}><option value=">=">≥</option><option value="<=">≤</option></select>
                          <input className="input" aria-label={t("경계값")} value={o.th} onChange={(e) => setO(i, { th: e.target.value })} /></span>
                      ) : <span className="small muted">{t("최적화에 쓰지 않음")}</span>}</td>
                      <td>{o.role === "objective" ? <input className="input" aria-label={t("기준점")} value={o.ref} onChange={(e) => setO(i, { ref: e.target.value })} /> : null}</td>
                      <td><span className="cfg-pair">
                        <input className="input" aria-label={t("허용 하한")} value={o.lo} onChange={(e) => setO(i, { lo: e.target.value })} /><span aria-hidden="true">–</span>
                        <input className="input" aria-label={t("허용 상한")} value={o.hi} onChange={(e) => setO(i, { hi: e.target.value })} /></span></td>
                      <td><select className="select" aria-label={t("변환")} value={o.transform} onChange={(e) => setO(i, { transform: e.target.value })}>
                        <option value="none">{t("없음")}</option><option value="log">log</option><option value="logit">logit</option></select></td>
                      <td><input className="input" aria-label={t("단위")} value={o.unit} onChange={(e) => setO(i, { unit: e.target.value })} /></td>
                      <td><button type="button" className="icon-btn" aria-label={t("행 삭제")} onClick={() => set({ outcomes: value.outcomes.filter((_, j) => j !== i) })}>✕</button></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <button type="button" className="btn sm cfg-add" onClick={() => set({ outcomes: [...value.outcomes, blankO()] })}>+ {t("결과값 추가")}</button>
            <p className="small muted" style={{ margin: 0 }}>{t("비율형(0–100 %) 결과는 logit, 양수 크기형은 log 변환을 권장합니다. 최소화 목표는 내부에서 부호를 바꿔 최대화합니다.")}</p>
          </section>

          <section className="cfg-section">
            <h3>{t("4. 변수 간 제약")} <span className="small muted">{t("예: T + 10*P <= 300, 구리 + 아연 == 100")}</span></h3>
            {value.constraints.map((c, i) => (
              <div className="row" key={i}>
                <input className="input mono grow" aria-label={t("제약식")} value={c} onChange={(e) => set({ constraints: value.constraints.map((x, j) => (j === i ? e.target.value : x)) })} />
                <button type="button" className="icon-btn" aria-label={t("행 삭제")} onClick={() => set({ constraints: value.constraints.filter((_, j) => j !== i) })}>✕</button>
              </div>
            ))}
            <button type="button" className="btn sm cfg-add" onClick={() => set({ constraints: [...value.constraints, ""] })}>+ {t("제약식 추가")}</button>
            {value.forbidden.length > 0 && <p className="small muted" style={{ margin: 0 }}>{t("금지 영역 {{n}}개(거절한 조건 주변 등)", { n: value.forbidden.length })}:{" "}
              {value.forbidden.map((f, i) => <span key={i} className="tag neutral" style={{ marginRight: 4 }}>{Object.entries(f).map(([k, v]) => `${k} ${Array.isArray(v) ? `${Number(v[0]).toPrecision(4)}–${Number(v[1]).toPrecision(4)}` : v}`).join(", ")}
                <button type="button" className="lit-history-x" aria-label={t("금지 영역 삭제")} onClick={() => set({ forbidden: value.forbidden.filter((_, j) => j !== i) })}>×</button></span>)}</p>}
          </section>

          <section className="cfg-section">
            <h3>{t("5. 예산과 운영")}</h3>
            <div className="cfg-budget">
              {([["total_runs", "전체 실험 횟수"], ["initial_runs", "초기 실험 수(auto = 자동)"], ["batch_size", "배치 크기(동시 실험 수)"],
                ["replicates", "반복 실험 수(노이즈 추정)"], ["reference_every", "기준점 재측정 간격(0 = 안 함)"],
                ["max_high_cost_changes", "새 수준 허용 횟수(변경 비용 높음)"], ["new_level_ratio", "새 수준 기준 배율(a_new/a_exist)"],
                ["stall_rounds", "개선 정체 판단 라운드 수"]] as [keyof EState["budget"], string][]).map(([k, l]) => (
                <label key={k} className="field"><span>{t(l)}</span><input className="input" value={value.budget[k]} onChange={(e) => setB(k, e.target.value)} /></label>
              ))}
            </div>
          </section>
        </>
      )}
    </div>
  );
}
