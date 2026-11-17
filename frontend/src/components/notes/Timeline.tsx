import { useState } from "react";
import { useTranslation } from "react-i18next";
import { qs } from "../../api";
import { useApi } from "../../hooks";
import { Empty, ErrorNote, Skeleton } from "../ui";
import { DiffView } from "./FilesPanel";

const TYPES: [string, string][] = [["note", "노트 작성"], ["milestone", "마일스톤"], ["file", "파일 버전 업로드"]];

export default function Timeline({ projectId, onOpen }: { projectId: number; onOpen: (target: { note?: number; file?: number }) => void }) {
  const { t } = useTranslation();
  const [types, setTypes] = useState<string[]>(["note", "milestone", "file"]);
  const tl = useApi<any>(`/projects/${projectId}/timeline${qs({ types: types.join(",") || "none" })}`);
  const [open, setOpen] = useState<string | null>(null);
  const label = (ty: string) => t(TYPES.find(([k]) => k === ty)![1]);

  return (
    <div className="stack">
      <fieldset className="row" style={{ border: 0, padding: 0, margin: 0 }}>
        <legend className="sr-only">{t("이벤트 종류 필터")}</legend>
        {TYPES.map(([k, l]) => (
          <label key={k} className="row small"><input type="checkbox" checked={types.includes(k)}
            onChange={(e) => setTypes(e.target.checked ? [...types, k] : types.filter((x) => x !== k))} /> {t(l)}</label>
        ))}
      </fieldset>
      {tl.loading ? <Skeleton lines={6} /> : tl.error ? <ErrorNote message={tl.error} onRetry={tl.reload} /> :
        tl.data.events.length === 0 ? <Empty title={t("표시할 이벤트가 없습니다")}>{t("노트를 쓰거나 파일을 올리면 시간순으로 여기에 나타납니다.")}</Empty> : (
          <ol className="timeline" style={{ listStyle: "none", margin: "0 0 0 110px" }}>
            {tl.data.events.map((e: any, i: number) => {
              const key = `${e.type}-${i}`;
              const isOpen = open === key;
              return (
                <li key={key} className={"tl-item " + e.type}>
                  <span className="tl-date">{e.date}</span>
                  <button className="card" aria-expanded={isOpen} onClick={() => setOpen(isOpen ? null : key)} style={{ padding: "8px 12px" }}>
                    <span className={"tag " + (e.type === "file" ? "info" : e.type === "milestone" ? (e.done ? "ok" : "warn") : "")}>{label(e.type)}</span>{" "}
                    <strong>{e.title}</strong>{e.type === "milestone" && <span className="muted small"> · {t(e.detail)}</span>}
                  </button>
                  {isOpen && (
                    <div className="card stack" style={{ marginTop: 6, background: "var(--color-surface-muted)" }}>
                      {e.type === "note" && (<>
                        <p style={{ whiteSpace: "pre-wrap" }}>{e.detail}{e.detail.length >= 300 ? "…" : ""}</p>
                        {e.tags?.length > 0 && <div className="row">{e.tags.map((x: string) => <span className="tag neutral" key={x}>{x}</span>)}</div>}
                        <button className="btn sm" style={{ alignSelf: "flex-start" }} onClick={() => onOpen({ note: e.ref.note_id })}>{t("노트 열기")}</button>
                      </>)}
                      {e.type === "milestone" && <p>{e.done ? t("완료한 마일스톤입니다.") : t("예정된 마일스톤입니다.")} ({e.date})</p>}
                      {e.type === "file" && (<>
                        <p className="small muted">{e.detail}</p>
                        {e.has_previous ? <DiffView fileId={e.ref.file_id} a={e.ref.version - 1} b={e.ref.version} /> : <p className="small">{t("첫 버전입니다.")}</p>}
                        <button className="btn sm" style={{ alignSelf: "flex-start" }} onClick={() => onOpen({ file: e.ref.file_id })}>{t("파일 열기")}</button>
                      </>)}
                    </div>
                  )}
                </li>
              );
            })}
          </ol>
        )}
    </div>
  );
}
