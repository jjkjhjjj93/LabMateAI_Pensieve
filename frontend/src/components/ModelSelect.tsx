import { useEffect, useId, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { api } from "../api";

type Model = { id: string; label: string; owner: string };
const CUSTOM = "__custom__";
const OWNER: Record<string, string> = {
  claude: "Anthropic", anthropic: "Anthropic", openai: "OpenAI", gemini: "Google", google: "Google", xai: "xAI",
  upstage: "국내", deepseek: "기타", zhipu: "기타", moonshot: "기타", ollama: "Ollama",
};

/** 모델 선택: 드롭다운에서 고르고, 목록에 없으면 '직접 입력'. */
export default function ModelSelect({ provider, value, onChange, label, apiKey, baseUrl }: {
  provider: string; value: string; onChange: (v: string) => void; label: string; apiKey?: string; baseUrl?: string;
}) {
  const { t } = useTranslation();
  const id = useId();
  const [models, setModels] = useState<Model[]>([]);
  const [source, setSource] = useState<"live" | "builtin" | "">("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const [custom, setCustom] = useState(false);
  const first = useRef(true);

  const load = async (refresh: boolean) => {
    setBusy(true);
    try {
      const r = await api.post<{ models: Model[]; source: "live" | "builtin"; message: string }>("/llm/models",
        { provider, api_key: apiKey || "", base_url: baseUrl || "", refresh });
      setModels(r.models); setSource(r.source); setMessage(r.message);
    } catch (e: any) { setMessage(e.message); } finally { setBusy(false); }
  };
  useEffect(() => { load(false); /* 공급자 바뀌면 다시 */ // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [provider]);
  // 저장된 값이 목록에 없으면 직접 입력 칸으로 보여준다
  useEffect(() => {
    if (!models.length) return;
    if (first.current) { first.current = false; setCustom(!!value && !models.some((m) => m.id === value)); }
  }, [models, value]);

  const groups: Record<string, Model[]> = {};
  models.forEach((m) => { (groups[OWNER[m.owner] || m.owner || t("모델")] ||= []).push(m); });
  const inList = models.some((m) => m.id === value);

  return (
    <div className="field">
      <label htmlFor={id}><span>{label}</span></label>
      <div className="row" style={{ flexWrap: "nowrap", gap: 4 }}>
        <select id={id} className="select" style={{ flex: 1, minWidth: 0 }} value={custom || (!inList && value) ? CUSTOM : value}
          onChange={(e) => { if (e.target.value === CUSTOM) { setCustom(true); } else { setCustom(false); onChange(e.target.value); } }}>
          {!value && !custom && <option value="">{t("모델을 고르세요")}</option>}
          {Object.entries(groups).map(([g, list]) => (
            <optgroup key={g} label={g}>{list.map((m) => <option key={m.id} value={m.id}>{m.label !== m.id ? `${m.label} (${m.id})` : m.id}</option>)}</optgroup>
          ))}
          <option value={CUSTOM}>{t("직접 입력…")}</option>
        </select>
        <button type="button" className="btn sm" onClick={() => load(true)} disabled={busy} title={t("계정에서 쓸 수 있는 모델 목록을 다시 불러옵니다")}
          aria-label={`${label} ${t("목록 새로고침")}`}>{busy ? "…" : "↻"}</button>
      </div>
      {(custom || (!inList && value)) && (
        <input className="input" style={{ marginTop: 4 }} aria-label={`${label} ${t("직접 입력")}`} placeholder={t("모델 ID를 입력하세요")}
          value={value} onChange={(e) => onChange(e.target.value.trim())} />
      )}
      {message && <span className="small" style={{ color: source === "live" ? "var(--color-success)" : "var(--color-text-muted)" }}>{message}</span>}
    </div>
  );
}
