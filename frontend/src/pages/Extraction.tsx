import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useSearchParams } from "react-router-dom";
import { api, fmtDateTime } from "../api";
import { Empty, ErrorNote, JobProgress, PageHead, Skeleton, Toast } from "../components/ui";
import { useApi, useJob, useToast } from "../hooks";

const PROVIDER_NAME: Record<string, string> = {
  anthropic: "Anthropic", openai: "OpenAI", gemini: "Google Gemini", ku_gateway: "고려대학교 API Gateway", ollama: "Ollama (로컬)",
};

function ParamRow({ p, exId, onChanged }: { p: any; exId: number; onChanged: () => void }) {
  const { t } = useTranslation();
  const [edit, setEdit] = useState(false);
  const [f, setF] = useState({ name: p.name, value: p.value, unit: p.unit });
  const save = async (patch = f) => { await api.put(`/extractions/${exId}/params/${p.id}`, { ...patch, verified_by_user: true }); setEdit(false); onChanged(); };
  const status = p.verified_by_user ? <span className="tag ok">{t("검증됨")}</span> : p.needs_review ? <span className="tag warn">{t("확인 필요")}</span> : <span className="tag neutral">{t("자동 추출")}</span>;
  return (
    <tr>
      {edit ? (<>
        <td><input className="input" aria-label={t("항목")} value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></td>
        <td><input className="input" aria-label={t("값")} value={f.value} onChange={(e) => setF({ ...f, value: e.target.value })} /></td>
        <td><input className="input" aria-label={t("단위")} value={f.unit} onChange={(e) => setF({ ...f, unit: e.target.value })} /></td>
      </>) : (<><td>{p.name}</td><td><strong>{p.value}</strong></td><td>{p.unit}</td></>)}
      <td>p.{p.source_page}{p.source_ref && ` · ${p.source_ref}`}<div className="small muted">{{ text: t("본문"), table: t("표"), graph: t("그래프 판독"), llm: "LLM" }[p.method as string] || p.method}</div></td>
      <td>{status}</td>
      <td className="small muted" style={{ maxWidth: 280 }}>{p.context}</td>
      <td style={{ whiteSpace: "nowrap" }}>
        {edit ? (<><button className="btn sm primary" onClick={() => save()}>{t("저장")}</button> <button className="btn sm ghost" onClick={() => setEdit(false)}>{t("취소")}</button></>) : (<>
          {!p.verified_by_user && <button className="btn sm" onClick={() => save({ name: p.name, value: p.value, unit: p.unit })}>{t("검증")}</button>}{" "}
          <button className="btn sm ghost" onClick={() => setEdit(true)}>{t("수정")}</button>{" "}
          <button className="btn sm ghost" aria-label={`${p.name} ${t("삭제")}`} onClick={async () => { await api.del(`/extractions/${exId}/params/${p.id}`); onChanged(); }}>✕</button>
        </>)}
      </td>
    </tr>
  );
}

export default function Extraction() {
  const { t } = useTranslation();
  const [params, setParams] = useSearchParams();
  const list = useApi<any[]>("/extractions");
  const caps = useApi<any>("/extractions/capabilities");
  const [current, setCurrent] = useState<number | null>(null);
  const detail = useApi<any>(current ? `/extractions/${current}` : null);
  const [graphs, setGraphs] = useState(false);
  const [onlyReview, setOnlyReview] = useState(false);
  const file = useRef<HTMLInputElement>(null);
  const toast = useToast();
  const { job, running, track } = useJob(() => { list.reload(true); detail.reload(true); });
  const started = useRef(false);

  const start = async (fd: FormData) => {
    fd.append("read_graphs", String(graphs));
    try { const r = await api.upload("/extractions", fd); setCurrent(r.id); track(r.job_id); } catch (e: any) { toast.show(e.message); }
  };
  useEffect(() => {  // 문헌 카드/첨부 파일에서 넘어온 경우 바로 시작
    const fileId = params.get("file"), paperId = params.get("paper");
    if ((fileId || paperId) && !started.current) {
      started.current = true;
      const fd = new FormData();
      if (fileId) fd.append("file_id", fileId); else fd.append("paper_id", paperId!);
      start(fd); setParams({}, { replace: true });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  const upload = () => { const f = file.current?.files?.[0]; if (!f) { toast.show(t("PDF 파일을 선택하세요.")); return; } const fd = new FormData(); fd.append("file", f); start(fd); };
  const d = detail.data;
  const rows = (d?.params || []).filter((p: any) => !onlyReview || (p.needs_review && !p.verified_by_user));

  return (
    <>
      <PageHead title={t("Figure · 데이터 추출")} desc={t("PDF 본문·캡션·표에서 주요 Figure 목록과 실험 조건·성능 수치를 뽑아 출처와 함께 정리합니다.")} />
      <div className="notes-layout" style={{ gridTemplateColumns: "300px minmax(0,1fr)" }}>
        <aside className="stack">
          <section className="card stack" aria-label={t("새 추출")}>
            <h2>{t("PDF 올리기")}</h2>
            <p className="small muted">{t("합법적으로 보유한 PDF 또는 오픈 액세스 원문만 사용하세요. 파일은 이 서버에만 저장되며 원본 출처가 함께 기록됩니다.")}</p>
            <input ref={file} type="file" accept="application/pdf,.pdf" aria-label={t("PDF 파일")} />
            <label className="row small"><input type="checkbox" checked={graphs} disabled={!caps.data?.graph_reading_available} onChange={(e) => setGraphs(e.target.checked)} />
              {t("그래프 이미지 수치 판독 (선택)")}</label>
            {!caps.data?.graph_reading_available ? (
              <p className="small muted">{t("그래프 판독용 LLM이 설정되지 않았습니다.")} <Link to="/settings">{t("설정 → LLM → 그래프 판독용 모델")}</Link>{t("에서 고르세요.")}</p>
            ) : (<>
              <p className="small muted">{t("판독 모델")}: <strong>{caps.data.model.model}</strong> ({PROVIDER_NAME[caps.data.model.provider] ?? caps.data.model.provider}) · <Link to="/settings">{t("바꾸기")}</Link></p>
              {graphs && <div className="notice warn">{caps.data.graph_notice} {caps.data.model.is_local ? t("페이지 이미지는 이 컴퓨터의 로컬 모델로만 처리합니다.") : t("페이지 이미지가 외부 LLM으로 전송됩니다.")}
                {" "}{t("이미지 입력을 지원하지 않는 모델이면 판독 결과가 비거나 실패하며, 그 이유가 결과 화면에 표시됩니다.")}</div>}
            </>)}
            <button className="btn primary" onClick={upload} disabled={running}>{t("추출 시작")}</button>
            <JobProgress job={job} />
          </section>
          <section className="card stack" aria-label={t("추출 기록")}>
            <h2>{t("추출 기록")}</h2>
            {list.loading ? <Skeleton /> : list.error ? <ErrorNote message={list.error} onRetry={list.reload} /> :
              list.data!.length === 0 ? <p className="small muted">{t("아직 추출한 문서가 없습니다.")}</p> : (
                <nav className="vnav" aria-label={t("추출 기록")}>{list.data!.map((e) => (
                  <button key={e.id} className={current === e.id ? "active" : ""} onClick={() => setCurrent(e.id)}>
                    <div style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{e.title}</div>
                    <div className="small muted">{fmtDateTime(e.created_at)} · Figure {e.figure_count} · {t("값")} {e.param_count}</div>
                  </button>))}</nav>
              )}
          </section>
        </aside>
        <section className="stack" style={{ gap: 24 }}>
          {!current ? <Empty title={t("PDF를 올리거나 추출 기록을 선택하세요")}>{t("Figure 목록과 파라미터 표가 여기에 표시됩니다.")}</Empty> :
            detail.loading || running || !d ? <div className="card"><Skeleton lines={8} /></div> : detail.error ? <ErrorNote message={detail.error} onRetry={detail.reload} /> : (<>
              <div className="card stack">
                <div className="panel-title" style={{ marginBottom: 0 }}><h2>{d.title}</h2>
                  <div className="row">
                    <a className="btn sm" href={api.url(`/extractions/${d.id}/export?format=csv`)}>CSV</a>
                    <a className="btn sm" href={api.url(`/extractions/${d.id}/export?format=xlsx`)}>XLSX</a>
                    <button className="btn sm ghost" onClick={async () => { await api.del(`/extractions/${d.id}`); setCurrent(null); list.reload(true); }}>{t("삭제")}</button>
                  </div></div>
                <p className="small muted">{t("원본 출처")}: {d.source_note}</p>
                {d.options?.read_graphs && <div className="notice warn">{d.graph_notice}{d.options.graph_model && <> ({t("판독 모델")}: {d.options.graph_model})</>}</div>}
                {d.options?.graph_notes?.length > 0 && (
                  <div className="notice danger" role="alert"><strong>{t("그래프 판독 중 문제")}</strong>
                    <ul style={{ margin: "4px 0 0", paddingLeft: 18 }}>{d.options.graph_notes.map((n: string, i: number) => <li key={i}>{n}</li>)}</ul></div>
                )}
              </div>
              <div className="card stack">
                <h2>{t("주요 Figure · 표 목록")} <span className="muted small">({d.figures.length})</span></h2>
                {d.figures.length === 0 ? <Empty title={t("캡션을 찾지 못했습니다")}>{t("스캔본처럼 텍스트가 없는 PDF에서는 캡션을 인식할 수 없습니다.")}</Empty> : (
                  <div className="thumbs">{d.figures.map((f: any) => (
                    <figure key={f.id} style={{ margin: 0 }}>
                      {f.thumbnail_url && <a href={f.thumbnail_url} target="_blank" rel="noopener noreferrer"><img src={f.thumbnail_url} alt={`${f.page}${t("쪽 썸네일")}`} loading="lazy" /></a>}
                      <figcaption className="small"><strong>{f.kind === "table" ? "Table" : "Figure"} {f.figure_no}</strong> <span className="muted">· p.{f.page}</span><br />{f.caption.slice(0, 160)}{f.caption.length > 160 ? "…" : ""}</figcaption>
                    </figure>))}</div>
                )}
              </div>
              <div className="card stack">
                <div className="panel-title" style={{ marginBottom: 0 }}><h2>{t("주요 파라미터")} <span className="muted small">({rows.length})</span></h2>
                  <label className="row small"><input type="checkbox" checked={onlyReview} onChange={(e) => setOnlyReview(e.target.checked)} /> {t("확인 필요만 보기")}</label></div>
                <p className="small muted">{t("이름이 문맥에서 분명하지 않은 값은 ‘확인 필요’로 표시됩니다. 원문과 대조한 뒤 ‘검증’하거나 수정하세요.")}</p>
                {rows.length === 0 ? <Empty title={t("표시할 값이 없습니다")} /> : (
                  <div className="table-wrap"><table className="table">
                    <thead><tr><th>{t("항목")}</th><th>{t("값")}</th><th>{t("단위")}</th><th>{t("출처")}</th><th>{t("상태")}</th><th>{t("문맥")}</th><th></th></tr></thead>
                    <tbody>{rows.map((p: any) => <ParamRow key={p.id} p={p} exId={d.id} onChanged={() => detail.reload(true)} />)}</tbody>
                  </table></div>
                )}
              </div>
            </>)}
        </section>
      </div>
      <Toast msg={toast.msg} />
    </>
  );
}
