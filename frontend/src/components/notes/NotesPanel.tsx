import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { api, qs, todayStr } from "../../api";
import { useApi, useToast } from "../../hooks";
import { Empty, ErrorNote, Modal, Skeleton, Toast } from "../ui";
import SendNoteModal from "../optimize/SendNoteModal";
import FilesPanel from "./FilesPanel";

type Field = { name: string; value: string; unit: string };
const blank = () => ({ id: null as number | null, title: "", note_date: todayStr(), tags: "", body_md: "", conditions: [] as Field[], results: [] as Field[] });

function FieldRows({ label, rows, onChange }: { label: string; rows: Field[]; onChange: (r: Field[]) => void }) {
  const { t } = useTranslation();
  const set = (i: number, k: keyof Field, v: string) => onChange(rows.map((r, j) => (j === i ? { ...r, [k]: v } : r)));
  return (
    <fieldset style={{ border: "1px solid var(--color-border)", borderRadius: 6, padding: 10 }}>
      <legend className="small muted">{label}</legend>
      <div className="stack" style={{ gap: 6 }}>
        {rows.map((r, i) => (
          <div className="row" key={i} style={{ flexWrap: "nowrap" }}>
            <input className="input" placeholder={t("항목 (예: 온도)")} aria-label={`${label} ${i + 1} ${t("항목")}`} value={r.name} onChange={(e) => set(i, "name", e.target.value)} />
            <input className="input" placeholder={t("값")} aria-label={`${label} ${i + 1} ${t("값")}`} value={r.value} onChange={(e) => set(i, "value", e.target.value)} />
            <input className="input" style={{ width: 90 }} placeholder={t("단위")} aria-label={`${label} ${i + 1} ${t("단위")}`} value={r.unit} onChange={(e) => set(i, "unit", e.target.value)} />
            <button type="button" className="icon-btn" aria-label={t("행 삭제")} onClick={() => onChange(rows.filter((_, j) => j !== i))}>✕</button>
          </div>
        ))}
        <button type="button" className="btn sm" style={{ alignSelf: "flex-start" }} onClick={() => onChange([...rows, { name: "", value: "", unit: "" }])}>+ {t("행 추가")}</button>
      </div>
    </fieldset>
  );
}

export default function NotesPanel({ projectId, focusNote }: { projectId: number; focusNote?: number }) {
  const { t } = useTranslation();
  const notes = useApi<any[]>(`/notes${qs({ project_id: projectId })}`);
  const [form, setForm] = useState(blank());
  const [editing, setEditing] = useState(false);
  const [preview, setPreview] = useState(true);
  const [structured, setStructured] = useState(false);
  const [dirty, setDirty] = useState(false);
  const [confirmDel, setConfirmDel] = useState(false);
  const [sendOpt, setSendOpt] = useState(false);
  const toast = useToast();

  const open = async (id: number) => {
    const n = await api.get(`/notes/${id}`);
    const st = n.structured || {};
    setForm({ id: n.id, title: n.title, note_date: n.note_date, tags: (n.tags || []).join(", "), body_md: n.body_md, conditions: st.conditions || [], results: st.results || [] });
    setStructured(!!(st.conditions?.length || st.results?.length)); setEditing(true); setDirty(false);
  };
  useEffect(() => { setEditing(false); setForm(blank()); }, [projectId]);
  useEffect(() => { if (focusNote) open(focusNote).catch(() => undefined); }, [focusNote]);
  const set = (patch: Partial<ReturnType<typeof blank>>) => { setForm({ ...form, ...patch }); setDirty(true); };

  const save = async () => {
    if (!form.title.trim()) { toast.show(t("제목을 입력하세요.")); return; }
    const clean = (rows: Field[]) => rows.filter((r) => r.name.trim());
    const body = { project_id: projectId, title: form.title.trim(), note_date: form.note_date, body_md: form.body_md,
      tags: form.tags.split(",").map((s) => s.trim()).filter(Boolean),
      structured: structured ? { conditions: clean(form.conditions), results: clean(form.results) } : {} };
    try {
      const n = form.id ? await api.put(`/notes/${form.id}`, body) : await api.post("/notes", body);
      setForm({ ...form, id: n.id }); setDirty(false); notes.reload(true); toast.show(t("노트를 저장하고 색인했습니다."));
    } catch (e: any) { toast.show(e.message); }
  };
  const del = async () => { await api.del(`/notes/${form.id}`); setConfirmDel(false); setEditing(false); setForm(blank()); notes.reload(true); };

  return (
    <div className="notes-layout" style={{ gridTemplateColumns: "230px minmax(0,1fr)" }}>
      <div className="stack">
        <button className="btn primary" onClick={() => { setForm(blank()); setEditing(true); setStructured(false); setDirty(false); }}>+ {t("새 노트")}</button>
        {notes.loading ? <Skeleton lines={5} /> : notes.error ? <ErrorNote message={notes.error} onRetry={notes.reload} /> :
          notes.data!.length === 0 ? <Empty title={t("노트가 없습니다")}>{t("‘새 노트’로 첫 기록을 남겨 보세요.")}</Empty> : (
            <nav className="vnav" aria-label={t("노트 목록")}>
              {notes.data!.map((n) => (
                <button key={n.id} className={form.id === n.id && editing ? "active" : ""} onClick={() => open(n.id)}>
                  <div>{n.title}</div><div className="small muted">{n.note_date}{n.tags.length > 0 && ` · ${n.tags.join(", ")}`}</div>
                </button>
              ))}
            </nav>
          )}
      </div>
      {!editing ? <Empty title={t("노트를 선택하거나 새로 작성하세요")} /> : (
        <div className="stack">
          <div className="row">
            <label className="field grow"><span>{t("제목")}</span><input className="input" value={form.title} onChange={(e) => set({ title: e.target.value })} /></label>
            <label className="field"><span>{t("날짜")}</span><input type="date" className="input" value={form.note_date} onChange={(e) => set({ note_date: e.target.value })} /></label>
            <label className="field"><span>{t("태그 (쉼표로 구분)")}</span><input className="input" value={form.tags} onChange={(e) => set({ tags: e.target.value })} /></label>
          </div>
          <div className="row">
            <span className="small muted grow">{t("마크다운으로 작성합니다. “- [ ] 할 일”, “TODO: 할 일”은 오늘 할 일 후보로 제안됩니다.")}</span>
            <button className={"btn sm" + (preview ? " on" : "")} aria-pressed={preview} onClick={() => setPreview(!preview)}>{t("미리보기")}</button>
            <button className={"btn sm" + (structured ? " on" : "")} aria-pressed={structured} onClick={() => { setStructured(!structured); setDirty(true); }}>{t("실험 기록 필드")}</button>
          </div>
          <div className={preview ? "two-col" : ""} style={{ gap: 12 }}>
            <div><label className="sr-only" htmlFor="note-body">{t("본문")}</label>
              <textarea id="note-body" className="textarea" style={{ minHeight: 320, fontFamily: "var(--font-mono)", fontSize: 13 }} value={form.body_md} onChange={(e) => set({ body_md: e.target.value })} /></div>
            {preview && <div className="card md" style={{ minHeight: 320, overflow: "auto" }} aria-label={t("미리보기")}>{form.body_md ? <Markdown remarkPlugins={[remarkGfm]}>{form.body_md}</Markdown> : <span className="muted">{t("미리보기가 여기에 표시됩니다.")}</span>}</div>}
          </div>
          {structured && (
            <div className="two-col" style={{ gap: 12 }}>
              <FieldRows label={t("실험 조건")} rows={form.conditions} onChange={(r) => set({ conditions: r })} />
              <FieldRows label={t("결과 수치")} rows={form.results} onChange={(r) => set({ results: r })} />
            </div>
          )}
          <div className="row">
            <button className="btn primary" onClick={save} disabled={!dirty && !!form.id}>{t("저장")}</button>
            {form.id && <button className="btn" onClick={() => setConfirmDel(true)}>{t("삭제")}</button>}
            {form.id && structured && form.conditions.some((c) => c.name.trim()) && (
              <button className="btn" disabled={dirty} title={dirty ? t("먼저 저장하세요") : t("실험 조건·결과를 실험 최적화 캠페인의 실험으로 보냅니다")}
                onClick={() => setSendOpt(true)}>{t("실험 최적화로 보내기")}</button>)}
            {dirty && <span className="small muted">{t("저장하지 않은 변경이 있습니다.")}</span>}
          </div>
          {form.id ? (
            <section aria-label={t("첨부 파일")}><h3 style={{ margin: "8px 0" }}>{t("첨부 파일")}</h3><FilesPanel projectId={projectId} noteId={form.id} compact /></section>
          ) : <p className="small muted">{t("노트를 저장하면 파일을 첨부할 수 있습니다.")}</p>}
        </div>
      )}
      {sendOpt && form.id && <SendNoteModal noteId={form.id} onClose={() => setSendOpt(false)} />}
      {confirmDel && (
        <Modal title={t("노트 삭제")} onClose={() => setConfirmDel(false)}>
          <p>{t("‘{{name}}’ 노트를 삭제할까요? 이 작업은 되돌릴 수 없습니다. 첨부 파일은 프로젝트에 남습니다.", { name: form.title })}</p>
          <div className="row" style={{ justifyContent: "flex-end" }}><button className="btn" onClick={() => setConfirmDel(false)}>{t("취소")}</button><button className="btn primary" onClick={del}>{t("삭제")}</button></div>
        </Modal>
      )}
      <Toast msg={toast.msg} />
    </div>
  );
}
