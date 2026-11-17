import { useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { api } from "../api";
import { Empty, ErrorNote, Modal, PageHead, Skeleton, Toast } from "../components/ui";
import { useApi, useToast } from "../hooks";

type Kw = { term: string; term_ko: string; category_path: string; weight: "high" | "normal" | "low"; source: string };
type Cand = { term: string; term_ko: string; relation: string; reason: string; category_path?: string };
const WEIGHTS: [Kw["weight"], string][] = [["high", "높음"], ["normal", "보통"], ["low", "낮음"]];
const REL: Record<string, string> = { core: "핵심", synonym: "동의어", broader: "상위 개념", narrower: "하위 개념", related: "관련 분야" };

export default function Interests() {
  const { t } = useTranslation();
  const dict = useApi<any>("/dictionary");
  const sets = useApi<any[]>("/interest-sets");
  const [currentId, setCurrentId] = useState<number | null>(null);
  const [name, setName] = useState("");
  const [freeText, setFreeText] = useState("");
  const [kws, setKws] = useState<Kw[]>([]);
  const [dirty, setDirty] = useState(false);
  const [cands, setCands] = useState<Cand[] | null>(null);
  const [excluded, setExcluded] = useState<string[]>([]);
  const [suggestNote, setSuggestNote] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [manual, setManual] = useState("");
  const [confirmDel, setConfirmDel] = useState(false);
  const toast = useToast();

  const load = (s: any | null) => {
    setCurrentId(s?.id ?? null); setName(s?.name ?? ""); setFreeText(s?.free_text ?? ""); setKws(s?.keywords ?? []);
    setDirty(false); setCands(null); setExcluded([]);
  };
  useEffect(() => {
    if (sets.data && currentId === null && !dirty) load(sets.data.find((s) => s.is_active) || sets.data[0] || null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sets.data]);

  const has = (term: string) => kws.some((k) => k.term.toLowerCase() === term.toLowerCase());
  const add = (k: Partial<Kw> & { term: string }) => {
    if (has(k.term)) return;
    setKws([...kws, { term_ko: "", category_path: "", weight: "normal", source: "dictionary", ...k }]); setDirty(true);
  };
  const remove = (term: string) => { setKws(kws.filter((k) => k.term !== term)); setDirty(true); };
  const setWeight = (term: string, weight: Kw["weight"]) => { setKws(kws.map((k) => (k.term === term ? { ...k, weight } : k))); setDirty(true); };

  const save = async () => {
    if (!name.trim()) { toast.show(t("세트 이름을 입력하세요.")); return; }
    setBusy(true);
    try {
      const body = { name: name.trim(), free_text: freeText, keywords: kws };
      const s = currentId ? await api.put(`/interest-sets/${currentId}`, body) : await api.post("/interest-sets", body);
      await sets.reload(true); setCurrentId(s.id); setDirty(false); toast.show(t("저장했습니다."));
    } catch (e: any) { toast.show(e.message); } finally { setBusy(false); }
  };
  const activate = async () => { await api.post(`/interest-sets/${currentId}/activate`); await sets.reload(true); toast.show(t("이 세트를 문헌 추천에 사용합니다.")); };
  const del = async () => { await api.del(`/interest-sets/${currentId}`); setConfirmDel(false); setCurrentId(null); setDirty(false); const r = await api.get("/interest-sets"); sets.setData(r); load(r.find((s: any) => s.is_active) || r[0] || null); };
  const suggest = async () => {
    setBusy(true); setSuggestNote(null);
    try {
      const r = await api.post("/interests/suggest", { text: freeText });
      setCands(r.candidates); setExcluded([]); setSuggestNote(r.notice || (r.source === "llm" ? `${t("LLM 추천")} (${r.model})` : null));
    } catch (e: any) { setSuggestNote(e.message); } finally { setBusy(false); }
  };
  const current = sets.data?.find((s) => s.id === currentId);
  const groups = useMemo(() => {
    const g: Record<string, Cand[]> = {};
    (cands || []).filter((c) => !excluded.includes(c.term)).forEach((c) => { (g[c.relation] ||= []).push(c); });
    return g;
  }, [cands, excluded]);

  return (
    <>
      <PageHead title={t("관심 연구 영역")} desc={t("키워드 사전에서 고르거나 연구 설명을 입력해 추천받은 키워드로 관심 영역 세트를 만듭니다.")}>
        <label className="sr-only" htmlFor="set-select">{t("세트 선택")}</label>
        <select id="set-select" className="select" value={currentId ?? ""} onChange={(e) => load(sets.data!.find((s) => s.id === Number(e.target.value)) || null)}>
          {currentId === null && <option value="">{t("새 세트")}</option>}
          {(sets.data || []).map((s) => <option key={s.id} value={s.id}>{s.name}{s.is_active ? ` (${t("사용 중")})` : ""}</option>)}
        </select>
        <button className="btn" onClick={() => load(null)}>{t("새 세트")}</button>
        {current && !current.is_active && <button className="btn" onClick={activate}>{t("이 세트 사용")}</button>}
        {current && <button className="btn" onClick={() => setConfirmDel(true)}>{t("삭제")}</button>}
        <button className="btn primary" onClick={save} disabled={busy || (!dirty && !!currentId)}>{t("저장")}</button>
      </PageHead>
      {sets.error && <ErrorNote message={sets.error} onRetry={sets.reload} />}
      <div className="two-col">
        <section className="card" aria-label={t("키워드 사전")}>
          <div className="panel-title"><h2>{t("키워드 사전")}</h2><span className="small muted">{t("대분류 › 중분류 › 키워드")}</span></div>
          {dict.loading ? <Skeleton lines={8} /> : dict.error ? <ErrorNote message={dict.error} onRetry={dict.reload} /> : dict.data.categories.map((c: any) => (
            <details className="acc" key={c.name}>
              <summary>{c.name} <span className="muted small">({c.subcategories.reduce((n: number, s: any) => n + s.keywords.filter((k: any) => has(k.term)).length, 0)}{t("개 선택")})</span></summary>
              {c.subcategories.map((s: any) => (
                <div key={s.name} style={{ margin: "8px 0 4px 12px" }}>
                  <div className="small muted" style={{ marginBottom: 4 }}>{s.name}</div>
                  <div className="row">
                    {s.keywords.map((k: any) => (
                      <button key={k.term} className={"chip" + (has(k.term) ? " on" : "")} aria-pressed={has(k.term)} title={k.term}
                        onClick={() => has(k.term) ? remove(k.term) : add({ ...k, category_path: `${c.name} > ${s.name}` })}>{k.term_ko || k.term}</button>
                    ))}
                  </div>
                </div>
              ))}
            </details>
          ))}
        </section>
        <div className="stack" style={{ gap: 24 }}>
          <section className="card stack" aria-label={t("선택한 키워드")}>
            <label className="field"><span>{t("세트 이름")}</span>
              <input className="input" value={name} onChange={(e) => { setName(e.target.value); setDirty(true); }} placeholder={t("예: CO2 전환 촉매")} /></label>
            <div className="panel-title" style={{ marginBottom: 0 }}><h2>{t("선택한 키워드")} <span className="muted small">({kws.length})</span></h2></div>
            {sets.loading ? <Skeleton /> : kws.length === 0 ? <Empty title={t("아직 선택한 키워드가 없습니다")}>{t("왼쪽 사전에서 고르거나, 아래에 연구 설명을 입력해 추천받으세요.")}</Empty> : (
              <ul style={{ listStyle: "none", margin: 0, padding: 0 }}>
                {kws.map((k) => (
                  <li className="todo-item" key={k.term}>
                    <span className="grow"><strong>{k.term}</strong>{k.term_ko && <span className="muted"> · {k.term_ko}</span>}
                      {k.source !== "dictionary" && <span className="tag neutral" style={{ marginLeft: 6 }}>{k.source === "llm" ? t("추천") : t("직접 입력")}</span>}</span>
                    <span role="group" aria-label={`${k.term} ${t("가중치")}`} className="row" style={{ gap: 2 }}>
                      {WEIGHTS.map(([w, label]) => <button key={w} className={"btn sm" + (k.weight === w ? " on" : "")} aria-pressed={k.weight === w} onClick={() => setWeight(k.term, w)}>{t(label)}</button>)}
                    </span>
                    <button className="icon-btn" onClick={() => remove(k.term)} aria-label={`${k.term} ${t("삭제")}`}>✕</button>
                  </li>
                ))}
              </ul>
            )}
            <form className="row" style={{ flexWrap: "nowrap" }} onSubmit={(e) => { e.preventDefault(); if (manual.trim()) { add({ term: manual.trim(), source: "manual" }); setManual(""); } }}>
              <label className="sr-only" htmlFor="manual-kw">{t("키워드 직접 추가")}</label>
              <input id="manual-kw" className="input" value={manual} onChange={(e) => setManual(e.target.value)} placeholder={t("키워드 직접 추가 (영문 권장)")} />
              <button className="btn">{t("추가")}</button>
            </form>
          </section>
          <section className="card stack" aria-label={t("자유 입력 키워드 추천")}>
            <div className="panel-title" style={{ marginBottom: 0 }}><h2>{t("연구 설명으로 키워드 추천받기")}</h2></div>
            <label className="sr-only" htmlFor="free-text">{t("연구 설명")}</label>
            <textarea id="free-text" className="textarea" value={freeText} onChange={(e) => { setFreeText(e.target.value); setDirty(true); }}
              placeholder={t("연구 내용을 문장이나 초록 형태로 입력하세요. 동의어, 상위·하위 개념, 관련 분야 용어를 추천합니다.")} />
            <div className="row"><button className="btn primary" onClick={suggest} disabled={busy || freeText.trim().length < 5}>{t("키워드 추천")}</button>
              {suggestNote && <span className="small muted">{suggestNote}</span>}</div>
            {busy && !cands && <Skeleton />}
            {cands && (Object.keys(groups).length === 0 ? <Empty title={t("추천할 키워드를 찾지 못했습니다")} /> : Object.entries(groups).map(([rel, list]) => (
              <div key={rel}>
                <div className="small muted" style={{ marginBottom: 4 }}>{t(REL[rel] || rel)}</div>
                <ul style={{ listStyle: "none", margin: 0, padding: 0 }}>
                  {list.map((c) => (
                    <li className="todo-item" key={c.term}>
                      <span className="grow"><strong>{c.term}</strong>{c.term_ko && <span className="muted"> · {c.term_ko}</span>}
                        {c.reason && <span className="small muted"> — {c.reason}</span>}</span>
                      {has(c.term) ? <span className="tag ok">{t("채택됨")}</span> : (<>
                        <button className="btn sm" onClick={() => add({ term: c.term, term_ko: c.term_ko, category_path: c.category_path || "", source: "llm" })}>{t("채택")}</button>
                        <button className="btn sm ghost" onClick={() => setExcluded([...excluded, c.term])}>{t("제외")}</button>
                      </>)}
                    </li>
                  ))}
                </ul>
              </div>
            )))}
          </section>
        </div>
      </div>
      {confirmDel && (
        <Modal title={t("세트 삭제")} onClose={() => setConfirmDel(false)}>
          <p>{t("‘{{name}}’ 세트를 삭제할까요? 이 작업은 되돌릴 수 없습니다. 수집된 문헌 자체는 삭제되지 않습니다.", { name: current?.name })}</p>
          <div className="row" style={{ justifyContent: "flex-end" }}>
            <button className="btn" onClick={() => setConfirmDel(false)}>{t("취소")}</button><button className="btn primary" onClick={del}>{t("삭제")}</button>
          </div>
        </Modal>
      )}
      <Toast msg={toast.msg} />
    </>
  );
}
