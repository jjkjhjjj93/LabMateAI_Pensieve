import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { useSearchParams } from "react-router-dom";
import { api } from "../api";
import FilesPanel from "../components/notes/FilesPanel";
import NotesPanel from "../components/notes/NotesPanel";
import Timeline from "../components/notes/Timeline";
import RagChat from "../components/RagChat";
import { Empty, ErrorNote, Modal, PageHead, Skeleton, Toast } from "../components/ui";
import { useApi, useToast } from "../hooks";

const STATUS: [string, string][] = [["active", "진행"], ["on_hold", "보류"], ["done", "완료"]];
const SECTIONS: [string, string][] = [["overview", "개요"], ["notes", "노트"], ["files", "파일"], ["timeline", "타임라인"], ["qa", "AI Q&A"]];
const blank = () => ({ name: "", description: "", status: "active", start_date: "", end_date: "", keywords: "", sensitive: false, milestones: [] as any[] });

function Overview({ project, onSaved, onDeleted }: { project: any | null; onSaved: (p: any) => void; onDeleted: () => void }) {
  const { t } = useTranslation();
  const [f, setF] = useState(blank());
  const [confirm, setConfirm] = useState(false);
  const toast = useToast();
  useEffect(() => {
    setF(project ? { ...project, start_date: project.start_date || "", end_date: project.end_date || "", keywords: project.keywords.join(", "),
      milestones: project.milestones.map((m: any) => ({ ...m, due_date: m.due_date || "" })) } : blank());
  }, [project]);
  const save = async () => {
    if (!f.name.trim()) { toast.show(t("프로젝트 이름을 입력하세요.")); return; }
    const body = { name: f.name.trim(), description: f.description, status: f.status, start_date: f.start_date || null, end_date: f.end_date || null,
      keywords: f.keywords.split(",").map((s: string) => s.trim()).filter(Boolean), sensitive: f.sensitive,
      milestones: f.milestones.filter((m) => m.title.trim()).map((m) => ({ title: m.title.trim(), due_date: m.due_date || null, done: m.done })) };
    try { const p = project ? await api.put(`/projects/${project.id}`, body) : await api.post("/projects", body); toast.show(t("저장했습니다.")); onSaved(p); }
    catch (e: any) { toast.show(e.message); }
  };
  const ms = (i: number, patch: any) => setF({ ...f, milestones: f.milestones.map((m, j) => (j === i ? { ...m, ...patch } : m)) });
  return (
    <div className="stack">
      <div className="row">
        <label className="field grow"><span>{t("프로젝트 이름")}</span><input className="input" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></label>
        <label className="field"><span>{t("상태")}</span><select className="select" value={f.status} onChange={(e) => setF({ ...f, status: e.target.value })}>{STATUS.map(([v, l]) => <option key={v} value={v}>{t(l)}</option>)}</select></label>
        <label className="field"><span>{t("시작일")}</span><input type="date" className="input" value={f.start_date} onChange={(e) => setF({ ...f, start_date: e.target.value })} /></label>
        <label className="field"><span>{t("종료일")}</span><input type="date" className="input" value={f.end_date} onChange={(e) => setF({ ...f, end_date: e.target.value })} /></label>
      </div>
      <label className="field"><span>{t("설명")}</span><textarea className="textarea" style={{ minHeight: 60 }} value={f.description} onChange={(e) => setF({ ...f, description: e.target.value })} /></label>
      <label className="field"><span>{t("연결된 관심 키워드 (쉼표로 구분)")}</span><input className="input" value={f.keywords} onChange={(e) => setF({ ...f, keywords: e.target.value })} /></label>
      <label className="row"><input type="checkbox" checked={f.sensitive} onChange={(e) => setF({ ...f, sensitive: e.target.checked })} />
        <span>{t("민감 프로젝트")} <span className="small muted">— {t("노트와 파일을 로컬 임베딩·로컬 LLM으로만 처리하고 외부 LLM으로 보내지 않습니다.")}</span></span></label>
      <fieldset style={{ border: "1px solid var(--color-border)", borderRadius: 6, padding: 12 }}>
        <legend><strong>{t("마일스톤")}</strong></legend>
        <div className="stack" style={{ gap: 6 }}>
          {f.milestones.length === 0 && <span className="small muted">{t("마일스톤이 없습니다.")}</span>}
          {f.milestones.map((m, i) => (
            <div className="row" key={i} style={{ flexWrap: "nowrap" }}>
              <input type="checkbox" checked={m.done} aria-label={`${m.title || t("마일스톤")} ${t("완료")}`} onChange={(e) => ms(i, { done: e.target.checked })} />
              <input className="input" placeholder={t("마일스톤 제목")} aria-label={t("마일스톤 제목")} value={m.title} onChange={(e) => ms(i, { title: e.target.value })} />
              <input type="date" className="input" style={{ width: 160 }} aria-label={t("목표일")} value={m.due_date} onChange={(e) => ms(i, { due_date: e.target.value })} />
              <button className="icon-btn" aria-label={t("마일스톤 삭제")} onClick={() => setF({ ...f, milestones: f.milestones.filter((_, j) => j !== i) })}>✕</button>
            </div>
          ))}
          <button className="btn sm" style={{ alignSelf: "flex-start" }} onClick={() => setF({ ...f, milestones: [...f.milestones, { title: "", due_date: "", done: false }] })}>+ {t("마일스톤 추가")}</button>
        </div>
      </fieldset>
      <div className="row">
        <button className="btn primary" onClick={save}>{project ? t("저장") : t("프로젝트 만들기")}</button>
        {project && <button className="btn" onClick={() => setConfirm(true)}>{t("프로젝트 삭제")}</button>}
        {project && <span className="small muted">{t("노트 {{n}}개 · 파일 {{m}}개", { n: project.note_count, m: project.file_count })}</span>}
      </div>
      {confirm && (
        <Modal title={t("프로젝트 삭제")} onClose={() => setConfirm(false)}>
          <p>{t("‘{{name}}’ 프로젝트와 그 안의 노트 {{n}}개, 파일 {{m}}개(모든 버전)를 삭제합니다. 이 작업은 되돌릴 수 없습니다.", { name: project.name, n: project.note_count, m: project.file_count })}</p>
          <div className="row" style={{ justifyContent: "flex-end" }}><button className="btn" onClick={() => setConfirm(false)}>{t("취소")}</button>
            <button className="btn primary" onClick={async () => { await api.del(`/projects/${project.id}`); setConfirm(false); onDeleted(); }}>{t("삭제")}</button></div>
        </Modal>
      )}
      <Toast msg={toast.msg} />
    </div>
  );
}

export default function Notes() {
  const { t } = useTranslation();
  const [params, setParams] = useSearchParams();
  const projects = useApi<any[]>("/projects");
  const pid = params.get("project") ? Number(params.get("project")) : null;
  const creating = params.get("new") === "1";
  const num = (k: string) => (params.get(k) ? Number(params.get(k)) : undefined);
  const section = params.get("section") || (num("note") ? "notes" : num("file") ? "files" : "overview");
  const go = (p: Record<string, string | number | undefined>) => {
    const next = new URLSearchParams();
    Object.entries(p).forEach(([k, v]) => { if (v !== undefined && v !== "") next.set(k, String(v)); });
    setParams(next);
  };
  useEffect(() => {  // 처음 들어오면 첫 프로젝트를 연다
    if (!pid && !creating && projects.data?.length) go({ project: projects.data[0].id });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projects.data, pid, creating]);
  const project = projects.data?.find((p) => p.id === pid) || null;
  const statusLabel = (s: string) => t(STATUS.find(([k]) => k === s)?.[1] || s);

  return (
    <>
      <PageHead title={t("연구 노트")} desc={t("프로젝트 단위로 노트와 첨부 파일을 관리하고, 기록에 근거해 질문합니다.")} />
      <div className="notes-layout">
        <aside className="card stack" aria-label={t("프로젝트")}>
          <button className="btn primary" onClick={() => go({ new: 1 })}>+ {t("새 프로젝트")}</button>
          {projects.loading ? <Skeleton lines={4} /> : projects.error ? <ErrorNote message={projects.error} onRetry={projects.reload} /> :
            projects.data!.length === 0 ? <p className="small muted">{t("프로젝트가 없습니다.")}</p> : (
              <nav className="vnav" aria-label={t("프로젝트 목록")}>
                {projects.data!.map((p) => (
                  <button key={p.id} className={p.id === pid ? "active" : ""} aria-current={p.id === pid ? "true" : undefined} onClick={() => go({ project: p.id })}>
                    <div>{p.name}</div>
                    <div className="small muted">{statusLabel(p.status)}{p.sensitive ? ` · ${t("민감")}` : ""}</div>
                  </button>
                ))}
              </nav>
            )}
          {project && (<>
            <hr style={{ border: 0, borderTop: "1px solid var(--color-border)", width: "100%", margin: 0 }} />
            <nav className="vnav" aria-label={t("프로젝트 메뉴")}>
              {SECTIONS.map(([k, l]) => <button key={k} className={section === k ? "active" : ""} aria-current={section === k ? "page" : undefined} onClick={() => go({ project: pid!, section: k })}>{t(l)}</button>)}
            </nav>
          </>)}
        </aside>
        <section className="card" aria-label={project ? project.name : t("프로젝트")}>
          {creating ? (<><h2 style={{ marginBottom: 12 }}>{t("새 프로젝트")}</h2><Overview project={null} onSaved={async (p) => { await projects.reload(true); go({ project: p.id }); }} onDeleted={() => undefined} /></>) :
            projects.loading ? <Skeleton lines={8} /> :
              !project ? <Empty title={t("프로젝트를 만들어 시작하세요")}>{t("프로젝트 안에 노트를 쓰고 파일을 첨부할 수 있습니다.")}</Empty> : (<>
                <div className="panel-title"><h2>{project.name} <span className="muted" style={{ fontWeight: 400 }}>· {t(SECTIONS.find(([k]) => k === section)?.[1] || "")}</span></h2>
                  <span className="row"><span className="tag">{statusLabel(project.status)}</span>{project.sensitive && <span className="tag warn">{t("민감 · 외부 전송 안 함")}</span>}</span></div>
                {section === "overview" && <Overview project={project} onSaved={() => projects.reload(true)} onDeleted={async () => { await projects.reload(true); go({}); }} />}
                {section === "notes" && <NotesPanel projectId={project.id} focusNote={num("note")} />}
                {section === "files" && <FilesPanel projectId={project.id} focus={{ file: num("file"), page: num("page"), row: num("row") }} />}
                {section === "timeline" && <Timeline projectId={project.id} onOpen={(x) => go({ project: project.id, ...(x.note ? { note: x.note } : { file: x.file }) })} />}
                {section === "qa" && (<><p className="small muted" style={{ marginBottom: 8 }}>{t("이 프로젝트의 노트와 파일만 근거로 답합니다. 홈 화면의 대화창과 같은 기능입니다.")}</p><RagChat fixedProjectId={project.id} heading={false} /></>)}
              </>)}
        </section>
      </div>
    </>
  );
}
