import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "./api";

/** 데이터 로딩 훅: { data, loading, error, reload } */
export function useApi<T = any>(path: string | null, deps: unknown[] = []) {
  const [data, setData] = useState<T | null>(null);
  const [loading, setLoading] = useState(!!path);
  const [error, setError] = useState<string | null>(null);
  const seq = useRef(0);
  const reload = useCallback(async (silent = false) => {
    if (!path) { setData(null); setLoading(false); return; }
    const mine = ++seq.current;
    if (!silent) setLoading(true);
    try {
      const d = await api.get<T>(path);
      if (mine === seq.current) { setData(d); setError(null); }
    } catch (e: any) {
      if (mine === seq.current) setError(e.message);
    } finally {
      if (mine === seq.current) setLoading(false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [path, ...deps]);
  useEffect(() => { reload(); }, [reload]);
  return { data, loading, error, reload, setData };
}

export type JobState = { id: number; status: string; progress: number; message: string; result: any } | null;

/** 비동기 작업 진행 상태 폴링 */
export function useJob(onDone?: (job: NonNullable<JobState>) => void) {
  const [job, setJob] = useState<JobState>(null);
  const timer = useRef<number>();
  const cb = useRef(onDone);
  cb.current = onDone;
  const stop = () => { if (timer.current) window.clearTimeout(timer.current); };
  const track = useCallback((jobId: number) => {
    stop();
    const tick = async () => {
      try {
        const j = await api.get(`/jobs/${jobId}`);
        setJob(j);
        if (j.status === "done" || j.status === "error") { cb.current?.(j); return; }
      } catch { /* 일시적 오류는 다음 폴링에서 재시도 */ }
      timer.current = window.setTimeout(tick, 900);
    };
    setJob({ id: jobId, status: "queued", progress: 0, message: "", result: {} });
    tick();
  }, []);
  useEffect(() => stop, []);
  const running = !!job && (job.status === "queued" || job.status === "running");
  return { job, running, track, clear: () => setJob(null) };
}

export function useToast() {
  const [msg, setMsg] = useState<string | null>(null);
  const t = useRef<number>();
  const show = useCallback((m: string) => {
    setMsg(m);
    if (t.current) window.clearTimeout(t.current);
    t.current = window.setTimeout(() => setMsg(null), 4000);
  }, []);
  return { msg, show };
}
