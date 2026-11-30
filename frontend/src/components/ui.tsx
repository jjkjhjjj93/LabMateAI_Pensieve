import { ReactNode, useEffect, useRef } from "react";
import { useTranslation } from "react-i18next";
import type { JobState } from "../hooks";

const PATHS: Record<string, string> = {
  home: "M3 11l9-8 9 8M5 10v10h5v-6h4v6h5V10",
  target: "M12 21a9 9 0 100-18 9 9 0 000 18zM12 16a4 4 0 100-8 4 4 0 000 8zM12 12h.01",
  papers: "M6 3h9l4 4v14H6zM14 3v5h5M9 12h7M9 16h7",
  tasks: "M4 6h2M4 12h2M4 18h2M9 6h11M9 12h11M9 18h11",
  notes: "M4 4h12l4 4v12H4zM8 10h8M8 14h8M8 18h5",
  flask: "M9 3h6M10 3v6l-5.5 9.5A1.7 1.7 0 006 21h12a1.7 1.7 0 001.5-2.5L14 9V3M7.2 15h9.6",
  shield: "M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6zM12 8v5M12 16h.01",
  settings: "M12 15a3 3 0 100-6 3 3 0 000 6zM19 12a7 7 0 00-.1-1.3l2-1.5-2-3.4-2.3 1a7 7 0 00-2.2-1.3L14 3h-4l-.4 2.5a7 7 0 00-2.2 1.3l-2.3-1-2 3.4 2 1.5a7 7 0 000 2.6l-2 1.5 2 3.4 2.3-1a7 7 0 002.2 1.3L10 21h4l.4-2.5a7 7 0 002.2-1.3l2.3 1 2-3.4-2-1.5c.1-.4.1-.9.1-1.3z",
  chevronLeft: "M15 6l-6 6 6 6", chevronRight: "M9 6l6 6-6 6",
  refresh: "M20 11a8 8 0 10-2.3 5.7M20 4v7h-7",
  thumbUp: "M7 11v9H4v-9zM7 11l4-8c1.5 0 2.5 1 2.5 2.5V9h5a2 2 0 012 2.3l-1.2 7A2 2 0 0117.3 20H7",
  x: "M6 6l12 12M18 6L6 18", send: "M4 12l16-8-6 16-3-7z", external: "M14 4h6v6M20 4l-9 9M18 14v6H4V6h6",
  plus: "M12 5v14M5 12h14", search: "M11 18a7 7 0 100-14 7 7 0 000 14zM20 20l-4.2-4.2", optimize: "M4 20h16M4 20V4M7 15l4-5 3 3 5-6M17 7h2v2", trash: "M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13",
};

export function Icon({ name, size = 18 }: { name: keyof typeof PATHS | string; size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8"
      strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
      <path d={PATHS[name]} />
    </svg>
  );
}

export function Skeleton({ lines = 3, height = 14 }: { lines?: number; height?: number }) {
  const { t } = useTranslation();
  return (
    <div className="stack" role="status" aria-label={t("불러오는 중")}>
      {Array.from({ length: lines }).map((_, i) => (
        <div key={i} className="skeleton" style={{ height, width: `${[100, 92, 70, 85][i % 4]}%` }} />
      ))}
    </div>
  );
}

export function CardSkeleton({ count = 3 }: { count?: number }) {
  return <div className="stack">{Array.from({ length: count }).map((_, i) => <div className="card" key={i}><Skeleton lines={4} /></div>)}</div>;
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return <div className="empty"><strong>{title}</strong>{children}</div>;
}

export function ErrorNote({ message, onRetry }: { message: string; onRetry?: () => void }) {
  const { t } = useTranslation();
  return (
    <div className="notice danger row" role="alert">
      <span className="grow">{message}</span>
      {onRetry && <button className="btn sm" onClick={onRetry}>{t("다시 시도")}</button>}
    </div>
  );
}

export function JobProgress({ job }: { job: JobState }) {
  if (!job) return null;
  if (job.status === "error") return <div className="notice danger" role="alert">작업 실패: {job.message}</div>;
  if (job.status === "done") return null;
  return (
    <div className="stack" style={{ gap: 4 }} role="status" aria-live="polite">
      <div className="progress" aria-hidden="true"><div style={{ width: `${Math.round(job.progress * 100)}%` }} /></div>
      <span className="small muted">{job.message || "작업 대기 중…"} ({Math.round(job.progress * 100)}%)</span>
    </div>
  );
}

export function Modal({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const prev = document.activeElement as HTMLElement | null;
    ref.current?.focus();
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    document.addEventListener("keydown", onKey);
    return () => { document.removeEventListener("keydown", onKey); prev?.focus(); };
  }, [onClose]);
  return (
    <div className="modal-backdrop" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="modal stack" role="dialog" aria-modal="true" aria-label={title} tabIndex={-1} ref={ref}>
        <div className="panel-title" style={{ marginBottom: 0 }}>
          <h2>{title}</h2>
          <button className="icon-btn" onClick={onClose} aria-label="닫기"><Icon name="x" /></button>
        </div>
        {children}
      </div>
    </div>
  );
}

export function Toast({ msg }: { msg: string | null }) {
  return msg ? <div className="toast" role="status" aria-live="polite">{msg}</div> : null;
}

export function PageHead({ title, desc, children }: { title: string; desc?: string; children?: ReactNode }) {
  return (
    <header className="page-head">
      <div><h1>{title}</h1>{desc && <p>{desc}</p>}</div>
      {children && <div className="row">{children}</div>}
    </header>
  );
}
