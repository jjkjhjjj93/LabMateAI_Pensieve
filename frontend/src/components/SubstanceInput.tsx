import { useEffect, useId, useState } from "react";
import { api, qs } from "../api";

/** 물질명 입력(한국어 별칭 자동완성). 영문 이름·CAS·화학식도 그대로 입력할 수 있다. */
export default function SubstanceInput({ value, onChange, placeholder, label, id, extra }: {
  value: string; onChange: (v: string) => void; placeholder?: string; label: string; id?: string;
  extra?: { value: string; label: string }[];  // 추가 후보(예: GRI-Mech 화학종 목록)
}) {
  const listId = useId();
  const [opts, setOpts] = useState<{ ko: string; query: string }[]>([]);
  useEffect(() => {
    const q = value.trim();
    if (!q || !/[가-힣]/.test(q)) { setOpts([]); return; }
    const h = window.setTimeout(() => { api.get(`/materials/suggest${qs({ q })}`).then(setOpts).catch(() => setOpts([])); }, 180);
    return () => window.clearTimeout(h);
  }, [value]);
  return (
    <>
      <input id={id} className="input" list={listId} value={value} aria-label={label} placeholder={placeholder}
        onChange={(e) => onChange(e.target.value)} autoComplete="off" maxLength={200} />
      <datalist id={listId}>
        {opts.map((o) => <option key={o.ko} value={o.ko}>{o.query}</option>)}
        {(extra || []).map((o) => <option key={"x" + o.value} value={o.value}>{o.label}</option>)}
      </datalist>
    </>
  );
}
