import { FormEvent, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useSearchParams } from "react-router-dom";
import { api, fmtDateTime, qs } from "../api";
import { Empty, ErrorNote, PageHead, Skeleton, Toast } from "../components/ui";
import { useApi, useToast } from "../hooks";

const SECTIONS: [string, string][] = [["ghs", "GHS 유해성 분류"], ["handling", "취급 및 보관"], ["first_aid", "응급조치"], ["exposure", "노출 방지"]];
const PURPOSE = "이 화면은 조회·참고 목적입니다. 위험 물질의 합성·제조·무기화에 관한 절차나 방법은 제공하지 않습니다.";

function SourceLink({ url }: { url: string }) {
  const { t } = useTranslation();
  if (!url) return null;
  return <a href={url} target="_blank" rel="noopener noreferrer">{t("원문 보기")} ↗</a>;
}

function MsdsCard({ rec, onChanged }: { rec: any; onChanged: () => void }) {
  const { t } = useTranslation();
  const [busy, setBusy] = useState(false);
  const ghs = rec.sections.ghs || {};
  return (
    <article className="card stack" id={`msds-${rec.id}`}>
      <div className="panel-title" style={{ marginBottom: 0 }}>
        <h3>{rec.substance} {rec.cas_no && <span className="muted">· CAS {rec.cas_no}</span>}</h3>
        <span className="row">
          {rec.needs_review && <span className="tag warn">{t("확인 필요")}</span>}
          <span className="tag neutral">{rec.source === "kosha" ? "KOSHA" : t("업로드 PDF")}</span>
        </span>
      </div>
      <p className="small muted">{t("조회 일자")}: {fmtDateTime(rec.retrieved_at)} · <SourceLink url={rec.source_url} /></p>
      <div className="notice warn">{rec.notice}</div>
      {rec.needs_review && <div className="notice">{t("일부 항목을 문서에서 찾지 못했습니다. 원문을 확인하세요.")}</div>}
      {SECTIONS.map(([k, label]) => {
        const text = k === "ghs" ? ghs.text : rec.sections[k];
        return (
          <details className="acc" key={k} open={k === "ghs"}>
            <summary>{t(label)}</summary>
            {k === "ghs" && (ghs.signal_word || ghs.h_codes?.length > 0) && (
              <div className="row" style={{ margin: "6px 0" }}>
                {ghs.signal_word && <span className="tag warn">{t("신호어")}: {ghs.signal_word}</span>}
                {(ghs.h_codes || []).map((h: string) => <span className="tag" key={h}>{h}</span>)}
                {(ghs.p_codes || []).map((p: string) => <span className="tag neutral" key={p}>{p}</span>)}
              </div>
            )}
            <p style={{ whiteSpace: "pre-wrap", marginTop: 6 }}>{text || <span className="muted">{t("문서에서 이 항목을 찾지 못했습니다.")}</span>}</p>
          </details>
        );
      })}
      <div className="row">
        <button className="btn sm" disabled={busy} onClick={async () => { setBusy(true); try { await api.post(`/msds/${rec.id}/index`); onChanged(); } finally { setBusy(false); } }}>
          {rec.indexed ? t("AI Q&A 색인 갱신") : t("AI Q&A 색인에 추가")}</button>
        {rec.indexed && <span className="tag ok">{t("색인됨")}</span>}
        <button className="btn sm ghost" onClick={async () => { await api.del(`/msds/${rec.id}`); onChanged(); }}>{t("목록에서 삭제")}</button>
      </div>
    </article>
  );
}

function Msds() {
  const { t } = useTranslation();
  const saved = useApi<any[]>("/msds");
  const [q, setQ] = useState("");
  const [res, setRes] = useState<any | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [substance, setSubstance] = useState("");
  const file = useRef<HTMLInputElement>(null);
  const toast = useToast();
  const [params] = useSearchParams();
  useEffect(() => { const id = params.get("msds"); if (id && saved.data) document.getElementById(`msds-${id}`)?.scrollIntoView(); }, [params, saved.data]);

  const runSearch = async (term: string) => {
    if (!term.trim()) return;
    setBusy(true); setErr(null); setRes(null);
    try { setRes(await api.get(`/msds/search${qs({ q: term.trim() })}`)); } catch (e2: any) { setErr(e2.message); } finally { setBusy(false); }
  };
  const search = (e: FormEvent) => { e.preventDefault(); runSearch(q); };
  useEffect(() => {  // 물질정보 화면의 ‘MSDS 조회’에서 넘어온 경우
    const term = params.get("q");
    if (term) { setQ(term); runSearch(term); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  const save = async (r: any) => {
    try { await api.post("/msds/kosha", { chem_id: r.chem_id, name: r.name, cas_no: r.cas_no }); saved.reload(true); toast.show(t("구조화하여 저장했습니다.")); }
    catch (e2: any) { toast.show(e2.message); }
  };
  const upload = async () => {
    const f = file.current?.files?.[0];
    if (!f) return;
    const fd = new FormData(); fd.append("file", f); fd.append("substance", substance);
    setBusy(true);
    try { const r = await api.upload("/msds/upload", fd); saved.reload(true); toast.show(r.needs_review ? t("구조화했지만 일부 항목은 확인이 필요합니다.") : t("MSDS를 구조화했습니다.")); if (file.current) file.current.value = ""; setSubstance(""); }
    catch (e2: any) { toast.show(e2.message); } finally { setBusy(false); }
  };

  return (
    <div className="two-col">
      <div className="stack" style={{ gap: 24 }}>
        <section className="card stack" aria-label={t("MSDS 검색")}>
          <h2>{t("공개 MSDS 검색")} <span className="small muted">{t("한국산업안전보건공단(KOSHA)")}</span></h2>
          <form className="row" style={{ flexWrap: "nowrap" }} onSubmit={search}>
            <label className="sr-only" htmlFor="msds-q">{t("물질명 또는 CAS 번호")}</label>
            <input id="msds-q" className="input" value={q} onChange={(e) => setQ(e.target.value)} placeholder={t("물질명 또는 CAS 번호 (예: 아세톤, 67-64-1)")} />
            <button className="btn primary" disabled={busy}>{t("검색")}</button>
          </form>
          {busy && !res && <Skeleton />}
          {err && <div className="notice warn" role="alert">{err} {err.includes("설정") && <Link to="/settings">{t("설정으로 이동")}</Link>}</div>}
          {res && (res.results.length === 0 ? <Empty title={t("검색 결과가 없습니다")} /> : (<>
            <p className="small muted">{t("조회 일자")}: {fmtDateTime(res.retrieved_at)} · <SourceLink url={res.portal_url} /></p>
            <div className="table-wrap"><table className="table">
              <thead><tr><th>{t("물질명")}</th><th>CAS</th><th>{t("최종 개정")}</th><th></th></tr></thead>
              <tbody>{res.results.map((r: any) => (
                <tr key={r.chem_id}><td>{r.name}</td><td>{r.cas_no}</td><td>{r.last_updated?.slice(0, 10)}</td>
                  <td><button className="btn sm" onClick={() => save(r)}>{t("상세 조회·저장")}</button></td></tr>
              ))}</tbody>
            </table></div>
            <div className="notice warn">{res.notice}</div>
          </>))}
        </section>
        <section className="card stack" aria-label={t("MSDS PDF 올리기")}>
          <h2>{t("보유한 MSDS PDF 구조화")}</h2>
          <p className="small muted">{t("올린 PDF에서 GHS 유해성 분류, 취급·보관, 응급조치, 노출 방지 항목을 찾아 정리합니다. API 키 없이 동작합니다.")}</p>
          <div className="row">
            <input className="input" style={{ width: 200 }} placeholder={t("물질명 (선택)")} aria-label={t("물질명")} value={substance} onChange={(e) => setSubstance(e.target.value)} />
            <input ref={file} type="file" accept="application/pdf,.pdf" aria-label={t("MSDS PDF 파일")} />
            <button className="btn primary" onClick={upload} disabled={busy}>{t("올리기")}</button>
          </div>
        </section>
      </div>
      <section className="stack" aria-label={t("저장한 MSDS")}>
        <h2>{t("저장한 MSDS")}</h2>
        {saved.loading ? <Skeleton lines={5} /> : saved.error ? <ErrorNote message={saved.error} onRetry={saved.reload} /> :
          saved.data!.length === 0 ? <Empty title={t("저장한 MSDS가 없습니다")}>{t("검색 결과를 저장하거나 PDF를 올리면 여기에 정리됩니다.")}</Empty> :
            saved.data!.map((r) => <MsdsCard key={r.id} rec={r} onChanged={() => saved.reload(true)} />)}
      </section>
      <Toast msg={toast.msg} />
    </div>
  );
}

function Laws() {
  const { t } = useTranslation();
  const [q, setQ] = useState("");
  const [target, setTarget] = useState("law");
  const [res, setRes] = useState<any | null>(null);
  const [sel, setSel] = useState<any | null>(null);
  const [detail, setDetail] = useState<any | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [explain, setExplain] = useState<Record<number, any>>({});
  const [question, setQuestion] = useState("");
  const bookmarks = useApi<any[]>("/laws/bookmarks");
  const toast = useToast();

  const search = async (e: FormEvent) => {
    e.preventDefault();
    if (!q.trim()) return;
    setBusy(true); setErr(null); setRes(null); setSel(null); setDetail(null);
    try { setRes(await api.get(`/laws/search${qs({ q: q.trim(), target })}`)); } catch (e2: any) { setErr(e2.message); } finally { setBusy(false); }
  };
  const open = async (r: any) => {
    setSel(r); setDetail(null); setExplain({}); setBusy(true); setErr(null);
    try { setDetail(await api.get(`/laws/detail${qs({ law_id: r.law_id, target: r.target })}`)); } catch (e2: any) { setErr(e2.message); } finally { setBusy(false); }
  };
  const openSaved = (b: any) => { setSel({ ...b, saved: true }); setDetail({ ...b.content, retrieved_at: b.retrieved_at }); setExplain({}); };
  const ask = async (i: number, a: any) => {
    setExplain({ ...explain, [i]: { loading: true } });
    try { setExplain({ ...explain, [i]: await api.post("/laws/explain", { title: sel.title, article_text: `${a.number} ${a.title}\n${a.text}`, question }) }); }
    catch (e2: any) { setExplain({ ...explain, [i]: { status: "error", text: e2.message } }); }
  };
  const bookmark = async (index: boolean) => {
    try { await api.post("/laws/bookmarks", { law_id: sel.law_id, target: sel.target, title: sel.title, kind: sel.kind, effective_date: sel.effective_date, source_url: sel.source_url, index });
      bookmarks.reload(true); toast.show(index ? t("저장하고 AI Q&A 색인에 추가했습니다.") : t("저장했습니다.")); } catch (e2: any) { toast.show(e2.message); }
  };
  const fmt = (d: string) => (d && d.length === 8 ? `${d.slice(0, 4)}-${d.slice(4, 6)}-${d.slice(6)}` : d);

  return (
    <div className="two-col">
      <div className="stack" style={{ gap: 24 }}>
        <section className="card stack" aria-label={t("법령 검색")}>
          <h2>{t("법령 검색")} <span className="small muted">{t("국가법령정보센터")}</span></h2>
          <form className="row" style={{ flexWrap: "nowrap" }} onSubmit={search}>
            <select className="select" aria-label={t("종류")} value={target} onChange={(e) => setTarget(e.target.value)}>
              <option value="law">{t("법령 (법률·시행령·시행규칙)")}</option><option value="admrul">{t("행정규칙 (고시·훈령)")}</option>
            </select>
            <label className="sr-only" htmlFor="law-q">{t("법령명")}</label>
            <input id="law-q" className="input" value={q} onChange={(e) => setQ(e.target.value)} placeholder={t("예: 화학물질관리법, 산업안전보건법")} />
            <button className="btn primary" disabled={busy}>{t("검색")}</button>
          </form>
          {busy && !res && <Skeleton />}
          {err && <div className="notice warn" role="alert">{err} {err.includes("설정") && <Link to="/settings">{t("설정으로 이동")}</Link>}</div>}
          {res && (res.results.length === 0 ? <Empty title={t("검색 결과가 없습니다")} /> : (
            <div className="table-wrap"><table className="table">
              <thead><tr><th>{t("이름")}</th><th>{t("구분")}</th><th>{t("시행일")}</th><th>{t("제·개정")}</th></tr></thead>
              <tbody>{res.results.map((r: any) => (
                <tr key={r.law_id} className={sel?.law_id === r.law_id ? "hl" : ""}>
                  <td><button className="btn ghost sm" onClick={() => open(r)}>{r.title}</button></td><td>{r.kind}</td><td>{fmt(r.effective_date)}</td><td>{r.revision_type}</td></tr>
              ))}</tbody>
            </table></div>
          ))}
        </section>
        <section className="card stack" aria-label={t("저장한 법령")}>
          <h2>{t("저장한 법령")}</h2>
          {bookmarks.loading ? <Skeleton /> : bookmarks.error ? <ErrorNote message={bookmarks.error} onRetry={bookmarks.reload} /> :
            bookmarks.data!.length === 0 ? <Empty title={t("저장한 법령이 없습니다")} /> : (
              <ul style={{ listStyle: "none", margin: 0, padding: 0 }}>{bookmarks.data!.map((b) => (
                <li className="todo-item" key={b.id}>
                  <button className="btn ghost sm grow" style={{ justifyContent: "flex-start" }} onClick={() => openSaved(b)}>{b.title}</button>
                  {b.indexed && <span className="tag ok">{t("색인됨")}</span>}<span className="small muted">{fmtDateTime(b.retrieved_at)}</span>
                  <button className="icon-btn" aria-label={`${b.title} ${t("삭제")}`} onClick={async () => { await api.del(`/laws/bookmarks/${b.id}`); bookmarks.reload(true); }}>✕</button>
                </li>))}</ul>
            )}
        </section>
      </div>
      <section className="card stack" aria-label={t("법령 내용")}>
        {!sel ? <Empty title={t("법령을 선택하세요")}>{t("조문, 시행일, 개정 정보와 원문 링크를 보여줍니다.")}</Empty> : !detail ? <Skeleton lines={8} /> : (<>
          <div className="panel-title" style={{ marginBottom: 0 }}><h2>{sel.title}</h2><span className="tag">{sel.kind}</span></div>
          <p className="small muted">{t("시행일")}: {fmt(detail.effective_date || sel.effective_date)} · {t("공포일")}: {fmt(detail.promulgation_date || "")}{detail.revision_type ? ` · ${detail.revision_type}` : ""} · {t("조회 일자")}: {fmtDateTime(detail.retrieved_at)} · <SourceLink url={sel.source_url} /></p>
          {!sel.saved && <div className="row"><button className="btn sm" onClick={() => bookmark(false)}>{t("저장")}</button><button className="btn sm" onClick={() => bookmark(true)}>{t("저장 + AI Q&A 색인")}</button></div>}
          <details className="acc"><summary>{t("개정 이력")}</summary>
            {detail.history?.length ? detail.history.map((h: any, i: number) => <div key={i} style={{ marginTop: 6 }}><strong className="small">{h.label}</strong><p className="small" style={{ whiteSpace: "pre-wrap" }}>{h.text}</p></div>) :
              <p className="small muted" style={{ marginTop: 6 }}>{t("이 응답에는 개정문이 포함되어 있지 않습니다.")}</p>}
            <p className="small" style={{ marginTop: 6 }}>{t("전체 연혁은 원문 페이지의 ‘연혁’에서 확인하세요.")} <SourceLink url={sel.source_url} /></p>
          </details>
          <label className="field"><span>{t("AI 해설에 물어볼 내용 (선택)")}</span>
            <input className="input" value={question} onChange={(e) => setQuestion(e.target.value)} placeholder={t("비워 두면 조문의 핵심 내용을 쉽게 풀어 설명합니다.")} /></label>
          <div className="notice">{t("AI 해설은 참고용이며 법률 자문이 아닙니다.")}</div>
          <div style={{ maxHeight: 640, overflow: "auto" }}>
            {detail.articles.length === 0 && <Empty title={t("조문을 불러오지 못했습니다")}>{t("원문 링크에서 확인하세요.")}</Empty>}
            {detail.articles.map((a: any, i: number) => (
              <details className="acc" key={i}>
                <summary>{a.number} {a.title}</summary>
                <p style={{ whiteSpace: "pre-wrap", marginTop: 6 }}>{a.text}</p>
                <button className="btn sm" style={{ marginTop: 6 }} onClick={() => ask(i, a)} disabled={explain[i]?.loading}>{t("AI 해설")}</button>
                {explain[i]?.loading && <Skeleton lines={2} />}
                {explain[i]?.text && <div className={"notice" + (explain[i].status === "ok" ? "" : " warn")} style={{ whiteSpace: "pre-wrap", marginTop: 6 }}>{explain[i].text}</div>}
              </details>
            ))}
          </div>
        </>)}
      </section>
      <Toast msg={toast.msg} />
    </div>
  );
}

export default function Safety({ view }: { view: "msds" | "laws" }) {
  const { t } = useTranslation();
  return (
    <>
      <PageHead title={view === "msds" ? t("안전물질 (MSDS) 조회") : t("법령 조회")} desc={t(PURPOSE)} />
      {view === "msds" ? <Msds /> : <Laws />}
    </>
  );
}
