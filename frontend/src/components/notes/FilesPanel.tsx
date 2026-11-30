import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { api, fmtDateTime, qs } from "../../api";
import { useApi, useJob } from "../../hooks";
import { Empty, ErrorNote, JobProgress, Modal, Skeleton } from "../ui";

export function DiffView({ fileId, a, b }: { fileId: number; a: number; b: number }) {
  const { t } = useTranslation();
  const d = useApi<any>(`/files/${fileId}/diff${qs({ a, b })}`);
  if (d.loading) return <Skeleton />;
  if (d.error) return <ErrorNote message={d.error} />;
  return (
    <div className="stack">
      <div className="notice"><strong>v{a} → v{b}</strong> · {d.data.summary}</div>
      {d.data.kind === "table" && d.data.details.length > 0 && (
        <div className="table-wrap"><table className="table">
          <thead><tr><th>{t("행")}</th><th>{t("열")}</th><th>{t("이전")}</th><th>{t("이후")}</th></tr></thead>
          <tbody>{d.data.details.map((x: any, i: number) => <tr key={i}><td>{x.row}</td><td>{x.column}</td><td className="diff-del">{x.before}</td><td className="diff-add">{x.after}</td></tr>)}</tbody>
        </table></div>
      )}
      {(d.data.kind === "code" || d.data.kind === "text") && d.data.details.length > 0 && (
        <pre className="code">{d.data.details.map((l: string, i: number) => (
          <div key={i} className={l.startsWith("+") && !l.startsWith("+++") ? "diff-add" : l.startsWith("-") && !l.startsWith("---") ? "diff-del" : ""}>{l || " "}</div>
        ))}</pre>
      )}
    </div>
  );
}

function Preview({ fileId, version, page, row }: { fileId: number; version?: number; page?: number; row?: number }) {
  const { t } = useTranslation();
  const p = useApi<any>(`/files/${fileId}/preview${qs({ v: version })}`);
  const target = useRef<HTMLElement | null>(null);
  useEffect(() => { target.current?.scrollIntoView({ block: "center" }); }, [p.data, page, row]);
  if (p.loading) return <Skeleton lines={6} />;
  if (p.error) return <ErrorNote message={p.error} />;
  const d = p.data;
  if (d.error) return <div className="notice warn">{d.error}</div>;
  if (d.kind === "table") return (
    <div className="table-wrap"><table className="table">
      <thead><tr><th>#</th>{d.header.map((h: string) => <th key={h}>{h}</th>)}</tr></thead>
      <tbody>{d.rows.map((r: string[], i: number) => (
        <tr key={i} className={row === i + 2 ? "hl" : ""} ref={row === i + 2 ? (el) => { target.current = el; } : undefined}>
          <td className="muted">{i + 2}</td>{r.map((c, j) => <td key={j}>{c}</td>)}</tr>
      ))}</tbody>
    </table></div>
  );
  if (d.pages) return (
    <div className="stack">{d.pages.map((pg: any) => (
      <div key={pg.page} ref={page === pg.page ? (el) => { target.current = el; } : undefined}>
        <div className="small muted">{d.kind === "slides" ? t("슬라이드") : "p."}{pg.page}{page === pg.page && <span className="tag warn" style={{ marginLeft: 6 }}>{t("인용 위치")}</span>}</div>
        <pre className="code" style={page === pg.page ? { borderColor: "var(--color-warning)" } : undefined}>{pg.text}</pre>
      </div>
    ))}</div>
  );
  if (d.text !== undefined) return <pre className="code">{d.text}</pre>;
  if (d.kind === "image") return <img src={api.url(`/files/${fileId}/download${qs({ v: version, inline: true })}`)} alt={d.file.filename} style={{ maxWidth: "100%" }} />;
  return <Empty title={t("이 형식은 미리보기를 지원하지 않습니다")}>{t("파일을 내려받아 확인하세요.")}</Empty>;
}

export default function FilesPanel({ projectId, noteId, focus, compact = false }: {
  projectId: number | null; noteId?: number; focus?: { file?: number; page?: number; row?: number }; compact?: boolean;
}) {
  const { t } = useTranslation();
  const files = useApi<any[]>(`/files${qs({ project_id: projectId })}`);
  const [open, setOpen] = useState<number | null>(focus?.file ?? null);
  const [ver, setVer] = useState<number | undefined>();
  const [cmp, setCmp] = useState<{ a: number; b: number } | null>(null);
  const [sensitive, setSensitive] = useState(false);
  const [source, setSource] = useState("");
  const [note, setNote] = useState<string | null>(null);
  const [del, setDel] = useState<any | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const { job, track } = useJob(() => files.reload(true));
  useEffect(() => { if (focus?.file) { setOpen(focus.file); setVer(undefined); setCmp(null); } }, [focus?.file, focus?.page, focus?.row]);

  const upload = async (list: FileList | null) => {
    if (!list?.length) return;
    const msgs: string[] = [];
    for (const f of Array.from(list)) {
      const fd = new FormData();
      fd.append("file", f);
      if (projectId) fd.append("project_id", String(projectId));
      if (noteId) fd.append("note_id", String(noteId));
      fd.append("sensitive", String(sensitive)); fd.append("source_note", source);
      try {
        const r = await api.upload("/files", fd);
        msgs.push(r.status === "duplicate" ? `${f.name}: ${t("최신 버전과 내용이 같아 저장하지 않았습니다.")}` :
          r.status === "new_version" ? `${f.name}: ${t("새 버전")} v${r.version} ${t("으로 저장했습니다 (이전 버전 보존).")}` : `${f.name}: ${t("업로드했습니다.")}`);
        if (r.same_content_as) msgs.push(`${f.name}: ${t("같은 내용의 파일이 이미 있습니다")} — ${r.same_content_as.filename} v${r.same_content_as.version}`);
        if (r.job_id) track(r.job_id);
      } catch (e: any) { msgs.push(`${f.name}: ${e.message}`); }
    }
    setNote(msgs.join("\n")); files.reload(true);
    if (input.current) input.current.value = "";
  };
  const list = (files.data || []).filter((f) => !noteId || f.note_id === noteId);
  const cur = list.find((f) => f.id === open) || (files.data || []).find((f) => f.id === open);

  return (
    <div className="stack">
      <div className="row">
        <input ref={input} type="file" multiple className="sr-only" id={`upload-${noteId ?? "p"}`} onChange={(e) => upload(e.target.files)} />
        <label htmlFor={`upload-${noteId ?? "p"}`} className="btn primary" tabIndex={0} onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") input.current?.click(); }}>{t("파일 올리기")}</label>
        <label className="row small"><input type="checkbox" checked={sensitive} onChange={(e) => setSensitive(e.target.checked)} /> {t("민감 파일 (로컬 처리만)")}</label>
        {!compact && <input className="input" style={{ width: 220 }} placeholder={t("출처 메모 (선택)")} aria-label={t("출처 메모")} value={source} onChange={(e) => setSource(e.target.value)} />}
        <span className="small muted">{t("PDF, XLSX, CSV, 코드, PPTX, 이미지, MSDS · 같은 이름은 새 버전으로 저장")}</span>
      </div>
      <JobProgress job={job} />
      {note && <div className="notice" style={{ whiteSpace: "pre-wrap" }} role="status">{note}</div>}
      {files.loading ? <Skeleton /> : files.error ? <ErrorNote message={files.error} onRetry={files.reload} /> :
        list.length === 0 ? <Empty title={t("첨부한 파일이 없습니다")}>{t("파일을 올리면 내용이 색인되어 AI Q&A에서 근거로 쓰입니다.")}</Empty> : (
          <div className="table-wrap" style={{ maxHeight: 320 }}><table className="table">
            <thead><tr><th>{t("파일")}</th><th>{t("종류")}</th><th>{t("버전")}</th><th>{t("최근 업로드")}</th><th></th></tr></thead>
            <tbody>{list.map((f) => { const last = f.versions[f.versions.length - 1]; return (
              <tr key={f.id} className={open === f.id ? "hl" : ""}>
                <td><button className="btn ghost sm" onClick={() => { setOpen(f.id); setVer(undefined); setCmp(null); }}>{f.filename}</button>{f.sensitive && <span className="tag warn">{t("민감")}</span>}</td>
                <td>{f.kind}{["pdf", "table", "code", "text", "slides"].includes(f.kind) && f.chunk_count === 0 &&
                  <span className="tag warn" style={{ marginLeft: 6 }} title={t("텍스트를 추출하지 못해 AI Q&A에서 찾을 수 없습니다. 스캔본 PDF라면 텍스트가 있는 PDF로 다시 올려 주세요.")}>{t("색인 0")}</span>}</td><td>v{last?.version_no} {f.versions.length > 1 && <span className="muted">({f.versions.length}{t("개")})</span>}</td>
                <td>{fmtDateTime(last?.uploaded_at)}</td>
                <td><button className="btn ghost sm" aria-label={`${f.filename} ${t("삭제")}`} onClick={() => setDel(f)}>{t("삭제")}</button></td>
              </tr>); })}</tbody>
          </table></div>
        )}
      {cur && (
        <div className="card stack" style={{ background: "var(--color-surface-muted)" }}>
          <div className="panel-title" style={{ marginBottom: 0 }}><h3>{cur.filename}</h3>
            <div className="row">
              {cur.kind === "pdf" && <Link className="btn sm" to={`/papers/extraction?file=${cur.id}`}>{t("Figure · 데이터 추출")}</Link>}
              {cur.kind === "table" && <Link className="btn sm" to={`/optimize/new?file=${cur.id}`} title={t("이 표를 이전 실험 데이터로 불러와 실험 최적화 캠페인을 만듭니다")}>{t("실험 최적화로 가져오기")}</Link>}
              <a className="btn sm" href={api.url(`/files/${cur.id}/download${qs({ v: ver })}`)}>{t("내려받기")}</a>
              <button className="btn sm ghost" onClick={() => setOpen(null)}>{t("닫기")}</button>
            </div></div>
          <div className="row">
            <span className="small muted">{t("버전")}:</span>
            {cur.versions.map((v: any) => (
              <button key={v.version_no} className={"chip" + ((ver ?? cur.versions[cur.versions.length - 1].version_no) === v.version_no && !cmp ? " on" : "")}
                title={`${fmtDateTime(v.uploaded_at)} · ${v.size.toLocaleString()} B · sha256 ${v.sha256.slice(0, 12)}…${v.source_note ? " · " + v.source_note : ""}`}
                onClick={() => { setVer(v.version_no); setCmp(null); }}>v{v.version_no}</button>
            ))}
            {cur.versions.length > 1 && (
              <button className={"btn sm" + (cmp ? " on" : "")} onClick={() => setCmp(cmp ? null : { a: cur.versions[cur.versions.length - 2].version_no, b: cur.versions[cur.versions.length - 1].version_no })}>{t("버전 비교")}</button>
            )}
            {cmp && (<>
              <select className="select" aria-label={t("이전 버전")} value={cmp.a} onChange={(e) => setCmp({ ...cmp, a: Number(e.target.value) })}>{cur.versions.map((v: any) => <option key={v.version_no} value={v.version_no}>v{v.version_no}</option>)}</select>
              <span>→</span>
              <select className="select" aria-label={t("이후 버전")} value={cmp.b} onChange={(e) => setCmp({ ...cmp, b: Number(e.target.value) })}>{cur.versions.map((v: any) => <option key={v.version_no} value={v.version_no}>v{v.version_no}</option>)}</select>
            </>)}
          </div>
          {cmp ? <DiffView fileId={cur.id} a={cmp.a} b={cmp.b} /> :
            <Preview fileId={cur.id} version={ver} page={focus?.file === cur.id ? focus?.page : undefined} row={focus?.file === cur.id ? focus?.row : undefined} />}
        </div>
      )}
      {del && (
        <Modal title={t("파일 삭제")} onClose={() => setDel(null)}>
          <p>{t("‘{{name}}’ 파일과 모든 버전({{n}}개)을 삭제할까요? 이 작업은 되돌릴 수 없습니다.", { name: del.filename, n: del.versions.length })}</p>
          <div className="row" style={{ justifyContent: "flex-end" }}>
            <button className="btn" onClick={() => setDel(null)}>{t("취소")}</button>
            <button className="btn primary" onClick={async () => { await api.del(`/files/${del.id}`); if (open === del.id) setOpen(null); setDel(null); files.reload(true); }}>{t("삭제")}</button>
          </div>
        </Modal>
      )}
    </div>
  );
}
