import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { useSearchParams } from "react-router-dom";
import { api, ApiError } from "../api";
import { ErrorNote, JobProgress, Modal, PageHead, Skeleton, Toast } from "../components/ui";
import ModelSelect from "../components/ModelSelect";
import { useApi, useJob, useToast } from "../hooks";
import i18n, { setLanguage } from "../i18n";

const PROFILE_KEYS: [string, string][] = [["methodology", "방법론"], ["journal_types", "저널 유형"], ["journals", "저널"], ["style", "초록 서술 특징"]];

function SecretField({ k, label, hint, info, values, onChange }: { k: string; label: string; hint?: string; info: any; values: Record<string, string>; onChange: (k: string, v: string) => void }) {
  const { t } = useTranslation();
  return (
    <label className="field"><span>{label} {info?.set && <span className="tag ok">{t("저장됨")} {info.masked}</span>}</span>
      <input className="input" type="password" autoComplete="off" value={values[k] ?? ""} onChange={(e) => onChange(k, e.target.value)}
        placeholder={info?.set ? t("바꾸려면 새 값을 입력") : (hint || "")} /></label>
  );
}

function ProfileEditor() {
  const { t } = useTranslation();
  const prof = useApi<any>("/profile");
  const metrics = useApi<any[]>("/metrics/recommendation");
  const [confirm, setConfirm] = useState(false);
  const toast = useToast();
  if (prof.loading) return <Skeleton lines={5} />;
  if (prof.error) return <ErrorNote message={prof.error} onRetry={prof.reload} />;
  const p = prof.data;
  const removeTag = async (side: "positive" | "negative", key: string, tag: string) => {
    const next = { positive: structuredClone(p.positive), negative: structuredClone(p.negative) };
    delete next[side][key][tag];
    prof.setData(await api.put("/profile", next)); toast.show(t("프로필을 수정했습니다."));
  };
  const Side = ({ side, title }: { side: "positive" | "negative"; title: string }) => (
    <div className="grow" style={{ minWidth: 260 }}>
      <h3 style={{ marginBottom: 6 }}>{title}</h3>
      {PROFILE_KEYS.every(([k]) => !Object.keys(p[side][k] || {}).length) ? <p className="small muted">{t("아직 신호가 없습니다.")}</p> :
        PROFILE_KEYS.map(([k, label]) => Object.keys(p[side][k] || {}).length > 0 && (
          <div key={k} style={{ marginBottom: 8 }}><div className="small muted">{t(label)}</div>
            <div className="row" style={{ marginTop: 2 }}>{Object.entries(p[side][k]).map(([tag, n]) => (
              <span className="chip static" key={tag}>{tag} <span className="muted">×{String(n)}</span>
                <button className="icon-btn" style={{ padding: 0 }} aria-label={`${tag} ${t("삭제")}`} onClick={() => removeTag(side, k, tag)}>✕</button></span>
            ))}</div></div>
        ))}
    </div>
  );
  return (
    <div className="stack">
      <p className="small muted">{t("좋아요 {{l}}건 · 관심없음 {{d}}건", { l: p.likes, d: p.dislikes })} · {p.likes + p.dislikes < p.cold_start_threshold ? t("피드백 {{n}}건 미만이라 키워드 중심으로 추천 중(콜드 스타트)", { n: p.cold_start_threshold }) : t("피드백을 반영해 추천 중")}
        {p.edited_by_user && <> · <span className="tag info">{t("직접 수정함 — 자동 갱신 중지")}</span></>}</p>
      <div className="row" style={{ alignItems: "flex-start", gap: 24 }}>
        <Side side="positive" title={t("선호 신호 (좋아요한 논문)")} /><Side side="negative" title={t("부정 신호 (관심없음 논문)")} />
      </div>
      <div className="row">
        <button className="btn" onClick={async () => { prof.setData(await api.post("/profile/rebuild")); toast.show(t("피드백에서 프로필을 다시 만들었습니다.")); }}>{t("피드백에서 다시 만들기")}</button>
        <button className="btn" onClick={() => setConfirm(true)}>{t("프로필 초기화")}</button>
      </div>
      <h3>{t("추천 정교화 효과")} <span className="small muted">— {t("추천 상위 {{n}}개 중 평가한 논문의 좋아요 비율", { n: p.weights.top_n })}</span></h3>
      {metrics.loading ? <Skeleton lines={2} /> : !metrics.data?.length ? <p className="small muted">{t("피드백을 남기면 날짜별로 기록됩니다.")}</p> : (
        <div className="table-wrap" style={{ maxHeight: 220 }}><table className="table">
          <thead><tr><th>{t("날짜")}</th><th>{t("좋아요 비율")}</th><th>{t("좋아요 / 평가")}</th><th>{t("단계")}</th></tr></thead>
          <tbody>{metrics.data.map((m) => (
            <tr key={m.date}><td>{m.date}</td>
              <td><div className="row" style={{ flexWrap: "nowrap" }}><div className="progress" style={{ width: 120 }} aria-hidden="true"><div style={{ width: `${m.like_ratio * 100}%` }} /></div>{Math.round(m.like_ratio * 100)}%</div></td>
              <td>{m.liked} / {m.rated}</td><td>{m.cold_start ? t("콜드 스타트") : t("피드백 반영")}</td></tr>))}</tbody>
        </table></div>
      )}
      {confirm && (
        <Modal title={t("프로필 초기화")} onClose={() => setConfirm(false)}>
          <p>{t("선호 프로필을 비웁니다. 좋아요·관심없음 기록 자체는 지워지지 않으며, ‘피드백에서 다시 만들기’로 복구할 수 있습니다.")}</p>
          <div className="row" style={{ justifyContent: "flex-end" }}><button className="btn" onClick={() => setConfirm(false)}>{t("취소")}</button>
            <button className="btn primary" onClick={async () => { prof.setData(await api.post("/profile/reset")); setConfirm(false); }}>{t("초기화")}</button></div>
        </Modal>
      )}
      <Toast msg={toast.msg} />
    </div>
  );
}

const PROVIDER_LABEL: Record<string, string> = {
  anthropic: "Anthropic (Claude)", openai: "OpenAI", gemini: "Google Gemini", ku_gateway: "고려대학교 API Gateway", ollama: "Ollama",
};

type IcalCheck = { index: number; label: string; ok: boolean; name?: string; upcoming?: number; message?: string };

/** 간편 연결: iCal 비공개 주소. OAuth 클라이언트·API 키가 필요 없다. */
function CalendarIcal({ saved, onSaved, toast }: { saved: { set: boolean }; onSaved: () => void; toast: (m: string) => void }) {
  const { t } = useTranslation();
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<IcalCheck[] | null>(null);
  const check = async () => {
    setBusy(true);
    try { setResult(await api.get<IcalCheck[]>("/calendar/ical/check")); } catch (e: any) { toast(e.message); } finally { setBusy(false); }
  };
  const save = async (value: string) => {
    setBusy(true);
    try {
      await api.put("/settings", { values: { calendar_ical_urls: value } });
      setText(""); onSaved();
      if (value.trim()) { setResult(await api.get<IcalCheck[]>("/calendar/ical/check")); toast(t("캘린더 주소를 저장했습니다.")); }
      else { setResult(null); toast(t("캘린더 주소를 삭제했습니다.")); }
    } catch (e: any) { toast(e.message); } finally { setBusy(false); }
  };
  return (
    <div className="stack">
      <div className="row"><h3>{t("간편 연결 — iCal 비공개 주소 (권장)")}</h3>
        {saved.set ? <span className="tag ok">{t("주소 저장됨")}</span> : <span className="tag neutral">{t("연결 안 됨")}</span>}</div>
      <p className="small muted">{t("OAuth 클라이언트나 API 키 없이, 캘린더의 iCal 주소만 붙여 넣으면 오늘·다가오는 일정을 읽어 옵니다(읽기 전용).")}</p>
      <ol className="small" style={{ margin: 0, paddingLeft: 20 }}>
        <li>{t("컴퓨터 브라우저에서 Google 캘린더를 열고 오른쪽 위 톱니바퀴 → 설정으로 들어갑니다.")}</li>
        <li>{t("왼쪽 ‘내 캘린더의 설정’에서 가져올 캘린더(보통 내 이름)를 누릅니다.")}</li>
        <li>{t("‘캘린더 통합’ 항목의 ‘iCal 형식의 비공개 주소’를 복사합니다. (‘공개 주소’가 아닙니다)")}</li>
        <li>{t("아래 칸에 붙여 넣고 저장합니다. 여러 캘린더는 한 줄에 하나씩 넣으세요.")}</li>
      </ol>
      <label className="sr-only" htmlFor="ical-urls">{t("iCal 주소")}</label>
      <textarea id="ical-urls" className="textarea" style={{ minHeight: 70, fontFamily: "var(--font-mono)", fontSize: 12.5 }} value={text}
        onChange={(e) => setText(e.target.value)} autoComplete="off" spellCheck={false}
        placeholder={saved.set ? t("저장된 주소를 바꾸려면 새 주소를 모두 붙여 넣으세요 (기존 주소는 보안을 위해 표시하지 않습니다)") : "https://calendar.google.com/calendar/ical/…/private-…/basic.ics"} />
      <div className="row">
        <button className="btn primary" disabled={busy || !text.trim()} onClick={() => save(text)}>{t("저장하고 연결 확인")}</button>
        {saved.set && <button className="btn" disabled={busy} onClick={check}>{t("연결 확인")}</button>}
        {saved.set && <button className="btn ghost" disabled={busy} onClick={() => save("")}>{t("연결 해제")}</button>}
      </div>
      {result && (
        <ul style={{ listStyle: "none", margin: 0, padding: 0 }} role="status">
          {result.map((r) => (
            <li key={r.index} className="todo-item">
              {r.ok ? <span className="tag ok">{t("연결됨")}</span> : <span className="tag warn">{t("실패")}</span>}
              <span className="grow">{r.label}{r.ok ? <> · <strong>{r.name || t("(이름 없는 캘린더)")}</strong> · {t("앞으로 30일 일정 {{n}}건", { n: r.upcoming })}</> : <> — {r.message}</>}</span>
            </li>
          ))}
        </ul>
      )}
      <p className="small muted">{t("비공개 주소를 아는 사람은 누구나 일정을 볼 수 있으므로 앱에서는 암호화해 저장하고 화면에 다시 표시하지 않습니다. 주소가 유출되었다면 Google 캘린더의 같은 화면에서 ‘재설정’을 누르고 새 주소를 넣으세요. 회사·학교 계정은 관리자가 이 기능을 꺼 두었을 수 있습니다. Outlook 등 iCal(ICS) 구독 주소를 주는 다른 캘린더도 넣을 수 있습니다.")}</p>
    </div>
  );
}

export default function Settings() {
  const { t } = useTranslation();
  const s = useApi<any>("/settings");
  const [vals, setVals] = useState<Record<string, string>>({});
  const [confirmMsg, setConfirmMsg] = useState<string | null>(null);
  const [params, setParams] = useSearchParams();
  const toast = useToast();
  const { job, track } = useJob((j) => toast.show(j.status === "done" ? t("색인을 다시 만들었습니다 (청크 {{n}}개).", { n: j.result.chunks }) : t("색인 작업에 실패했습니다.")));
  useEffect(() => {
    const g = params.get("google");
    if (g) { toast.show(g === "connected" ? t("Google 계정을 연결했습니다.") : g === "denied" ? t("Google 연결을 취소했습니다.") : t("Google 연결에 실패했습니다. 다시 시도하세요.")); setParams({}, { replace: true }); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  const set = (k: string, v: string) => setVals({ ...vals, [k]: v });
  const v = (k: string) => vals[k] ?? s.data?.values[k] ?? "";
  const save = async (confirm = false) => {
    const changed = Object.fromEntries(Object.entries(vals).filter(([k, val]) => val !== (s.data.values[k] ?? "")));
    if (!Object.keys(changed).length) { toast.show(t("변경한 내용이 없습니다.")); return; }
    try { s.setData(await api.put("/settings", { values: changed, confirm_external: confirm })); setVals({}); setConfirmMsg(null); toast.show(t("설정을 저장했습니다.")); }
    catch (e: any) { if (e instanceof ApiError && e.status === 409 && e.detail?.needs_confirmation) setConfirmMsg(e.detail.message); else toast.show(e.message); }
  };
  const connect = async () => { try { window.location.href = (await api.get("/auth/google/login")).url; } catch (e: any) { toast.show(e.message); } };
  if (s.loading) return (<><PageHead title={t("설정")} /><div className="card"><Skeleton lines={10} /></div></>);
  if (s.error) return (<><PageHead title={t("설정")} /><ErrorNote message={s.error} onRetry={s.reload} /></>);
  const d = s.data;
  const active = d.llm.active;
  const sec = (k: string, label: string, hint?: string) => <SecretField k={k} label={label} hint={hint} info={d.secrets[k]} values={vals} onChange={set} />;

  return (
    <>
      <PageHead title={t("설정")} desc={t("LLM·임베딩, 데이터 프라이버시, 계정 연결, 선호 프로필을 관리합니다.")}>
        <button className="btn primary" onClick={() => save()} disabled={!Object.keys(vals).length}>{t("변경 사항 저장")}</button>
      </PageHead>
      <div className="stack" style={{ gap: 24 }}>
        <section className="card stack" aria-labelledby="sec-llm">
          <h2 id="sec-llm">{t("LLM (요약 · 키워드 추천 · Q&A)")}</h2>
          <div className={"notice" + (active ? (active.is_local ? "" : " warn") : "")}>
            {active ? (active.is_local ? t("현재 로컬 모델 {{m}} 을(를) 사용합니다. 데이터가 외부로 전송되지 않습니다.", { m: active.model }) :
              t("현재 외부 공급자 {{p}} ({{m}}) 을(를) 사용합니다. 아래 ‘데이터 프라이버시’ 표를 확인하세요.", { p: PROVIDER_LABEL[active.provider] ?? active.provider, m: active.model })) :
              t("LLM이 설정되지 않았습니다. API 키를 입력하거나 Ollama를 실행하면 요약·추천·답변 생성이 켜집니다. 없어도 검색·수치 계산·발췌 답변은 동작합니다.")}
          </div>
          <div className="row" style={{ alignItems: "flex-end" }}>
            <label className="field"><span>{t("공급자")}</span>
              <select className="select" value={v("llm_provider") || "auto"} onChange={(e) => set("llm_provider", e.target.value)}>
                <option value="auto">{t("자동 (입력한 API 키 → 없으면 로컬)")}</option><option value="anthropic">Anthropic (Claude)</option>
                <option value="openai">OpenAI</option><option value="gemini">Google Gemini</option>
                <option value="ku_gateway">{t("고려대학교 API Gateway")}</option>
                <option value="ollama">{t("Ollama (로컬 전용)")}</option><option value="none">{t("사용 안 함")}</option>
              </select></label>
            <span className="small muted">Ollama: {d.llm.ollama_available ? t("실행 중") : t("연결 안 됨")}</span>
          </div>
          <div className="card stack" style={{ background: "var(--color-surface-muted)" }}>
            <h3>{t("고려대학교 API Gateway")} <span className="small muted">— {t("하나의 키로 GPT·Claude·Gemini·Grok 등 사용, 사용량만큼 고려대 크레딧 차감")}</span></h3>
            <div className="two-col" style={{ gap: 12 }}>
              {sec("ku_gateway_api_key", t("고려대 API 키"), t("API Gateway 화면에서 발급한 키"))}
              <ModelSelect provider="ku_gateway" label={t("고려대 게이트웨이 모델")} value={v("ku_gateway_model")} onChange={(x) => set("ku_gateway_model", x)}
                apiKey={vals.ku_gateway_api_key} baseUrl={vals.ku_gateway_base_url} />
            </div>
            <details className="small"><summary className="muted" style={{ cursor: "pointer" }}>{t("키 발급 방법 · Base URL")}</summary>
              <ol style={{ margin: "6px 0", paddingLeft: 20 }}>
                <li>{t("고려대학교 AI 플랫폼(베이즈)에 로그인합니다.")}</li>
                <li>{t("왼쪽 아래 ‘API Gateway’ → ‘API 키 생성’을 누릅니다.")}</li>
                <li>{t("생성된 키를 복사해 위 칸에 붙여 넣습니다. 키는 한 번만 표시되므로 안전한 곳에도 보관하세요.")}</li>
              </ol>
              <label className="field" style={{ maxWidth: 420 }}><span>Base URL</span>
                <input className="input" value={v("ku_gateway_base_url")} onChange={(e) => set("ku_gateway_base_url", e.target.value)} />
                <span>{t("키는 발급 화면에 표시된 Base URL에서만 동작합니다. 다르면 그 주소로 바꾸세요.")}</span></label>
            </details>
          </div>
          <div className="two-col" style={{ gap: 12 }}>
            {sec("anthropic_api_key", "Anthropic API 키", "sk-ant-…")}
            <ModelSelect provider="anthropic" label={t("Anthropic 모델")} value={v("anthropic_model")} onChange={(x) => set("anthropic_model", x)} apiKey={vals.anthropic_api_key} />
            {sec("openai_api_key", "OpenAI API 키", "sk-…")}
            <ModelSelect provider="openai" label={t("OpenAI 모델")} value={v("openai_model")} onChange={(x) => set("openai_model", x)} apiKey={vals.openai_api_key} />
            {sec("gemini_api_key", "Gemini API 키")}
            <ModelSelect provider="gemini" label={t("Gemini 모델")} value={v("gemini_model")} onChange={(x) => set("gemini_model", x)} apiKey={vals.gemini_api_key} />
            <label className="field"><span>{t("Ollama 주소")}</span><input className="input" value={v("ollama_base_url")} onChange={(e) => set("ollama_base_url", e.target.value)} /></label>
            <ModelSelect provider="ollama" label={t("Ollama 모델")} value={v("ollama_model")} onChange={(x) => set("ollama_model", x)} baseUrl={vals.ollama_base_url} />
          </div>
          <div className="card stack" style={{ background: "var(--color-surface-muted)" }}>
            <h3>{t("그래프 판독용 모델")} <span className="small muted">— {t("Figure·데이터 추출에서 그래프 이미지의 수치를 읽을 때만 사용")}</span></h3>
            <div className="two-col" style={{ gap: 12 }}>
              <label className="field"><span>{t("공급자")}</span>
                <select className="select" value={v("vision_provider")} onChange={(e) => { set("vision_provider", e.target.value); setVals((cur) => ({ ...cur, vision_provider: e.target.value, vision_model: "" })); }}>
                  <option value="">{t("기본 LLM과 같음")}</option>
                  <option value="ku_gateway">{t("고려대학교 API Gateway")}</option><option value="anthropic">Anthropic (Claude)</option>
                  <option value="openai">OpenAI</option><option value="gemini">Google Gemini</option><option value="ollama">{t("Ollama (로컬)")}</option>
                </select></label>
              {v("vision_provider") ? (
                <ModelSelect key={v("vision_provider")} provider={v("vision_provider")} label={t("그래프 판독 모델")} value={v("vision_model")}
                  onChange={(x) => set("vision_model", x)} />
              ) : (
                <div className="field"><span>{t("그래프 판독 모델")}</span>
                  <span className="small">{d.llm.vision ? <>{t("현재")}: <strong>{d.llm.vision.model}</strong> ({PROVIDER_LABEL[d.llm.vision.provider] ?? d.llm.vision.provider})</> : t("기본 LLM이 설정되지 않았습니다.")}</span></div>
              )}
            </div>
            <p className="small muted">{t("이미지 입력을 지원하는지, 얼마나 정확한지는 모델마다 다릅니다. 지원하지 않는 모델을 고르면 판독 결과가 비거나 실패하고, 그 이유가 추출 결과 화면에 표시됩니다. 공급자의 API 키는 위에서 입력한 것을 씁니다.")}</p>
          </div>
          <p className="small muted">{t("API 키는 암호화하여 저장하며 화면과 로그에 다시 표시하지 않습니다. ChatGPT Plus·Claude Pro 같은 채팅 구독에는 API 사용 권한이 포함되지 않으므로, 각 공급자의 API 콘솔에서 키를 발급해야 합니다.")}</p>
          <h3>{t("임베딩 (검색 색인)")}</h3>
          <div className="row" style={{ alignItems: "flex-end" }}>
            <label className="field"><span>{t("임베딩 방식")}</span>
              <select className="select" value={v("embedding_provider") || "hash"} onChange={(e) => set("embedding_provider", e.target.value)}>
                <option value="hash">{t("내장 해시 임베딩 (로컬, 설치 불필요)")}</option><option value="sentence-transformers">{t("sentence-transformers (로컬 모델, 별도 설치)")}</option>
                <option value="ollama">{t("Ollama 임베딩 (로컬)")}</option><option value="openai">{t("OpenAI 임베딩 (외부)")}</option>
                <option value="ku_gateway">{t("고려대 API Gateway 임베딩 (외부)")}</option>
              </select></label>
            <label className="field"><span>{t("임베딩 모델 (비우면 기본값)")}</span><input className="input" list="embedding-models" value={v("embedding_model")} onChange={(e) => set("embedding_model", e.target.value)} />
              <datalist id="embedding-models">{["text-embedding-3-small", "text-embedding-3-large", "gemini-embedding-2", "intfloat/multilingual-e5-small", "nomic-embed-text"].map((m) => <option key={m} value={m} />)}</datalist></label>
            <span className="small muted">{t("현재")}: {d.embedding.name} ({d.embedding.is_local ? t("로컬") : t("외부")})</span>
            <button className="btn" onClick={async () => track((await api.post("/index/rebuild")).job_id)}>{t("색인 다시 만들기")}</button>
          </div>
          <p className="small muted">{t("임베딩 방식을 바꾼 뒤에는 ‘색인 다시 만들기’를 눌러야 벡터 검색에 반영됩니다.")}</p>
          <JobProgress job={job} />
        </section>

        <section className="card stack" aria-labelledby="sec-privacy">
          <h2 id="sec-privacy">{t("데이터 프라이버시 — 어떤 데이터가 어디로 가는가")}</h2>
          <div className="table-wrap"><table className="table">
            <thead><tr><th>{t("기능")}</th><th>{t("전송되는 데이터")}</th><th>{t("전송 대상")}</th></tr></thead>
            <tbody>{d.privacy.map((r: any) => (
              <tr key={r.feature}><td>{r.feature}</td><td>{r.data}</td><td>{r.external ? <span className="tag warn">{t("외부")}</span> : <span className="tag ok">{t("로컬")}</span>} {r.destination}</td></tr>))}</tbody>
          </table></div>
          <p className="small muted">{t("프로젝트나 파일을 ‘민감’으로 표시하면 그 내용은 로컬 임베딩과 로컬 LLM으로만 처리합니다. 로컬 LLM이 없으면 해당 자료는 답변 생성에 쓰지 않고 발췌만 보여줍니다. 문헌 검색어(관심 키워드)는 문헌 데이터 소스(OpenAlex 등)로 전송됩니다.")}</p>
        </section>

        <section className="card stack" aria-labelledby="sec-google">
          <h2 id="sec-google">{t("캘린더 연동")}</h2>
          <CalendarIcal saved={d.secrets.calendar_ical_urls} onSaved={() => s.reload(true)} toast={toast.show} />
          <details className="acc" open={d.google.connected || undefined}>
            <summary>{t("고급: Google 계정 직접 연결 (OAuth 클라이언트 필요)")}</summary>
            <div className="stack" style={{ marginTop: 10 }}>
              <p className="small muted">{t("일정 보기는 위의 간편 연결로 충분합니다. Google Tasks(할 일)까지 가져오려면 Google Cloud Console에서 OAuth 클라이언트를 직접 발급해 아래에 입력하세요. 발급 방법은 README를 참고하세요.")}</p>
              {d.google.connected ? (
                <div className="row"><span className="tag ok">{t("연결됨")}</span><span>{d.google.email || t("(이메일 정보 없음)")}</span>
                  <button className="btn" onClick={connect}>{t("다시 연결")}</button>
                  <button className="btn" onClick={async () => { await api.del("/auth/google"); s.reload(true); toast.show(t("Google 연결을 해제하고 저장된 토큰을 삭제했습니다.")); }}>{t("연결 해제")}</button></div>
              ) : d.google.configured ? (
                <div className="row"><button className="btn primary" onClick={connect}>{t("Google 계정 연결")}</button>
                  <span className="small muted">{t("요청 권한: 캘린더 읽기 전용(calendar.readonly), 이메일 주소 확인")}</span></div>
              ) : null}
              <div className="two-col" style={{ gap: 12 }}>
                <label className="field"><span>{t("OAuth 클라이언트 ID")}</span><input className="input" value={v("google_client_id")} onChange={(e) => set("google_client_id", e.target.value)} /></label>
                {sec("google_client_secret", t("OAuth 클라이언트 보안 비밀"))}
              </div>
              <label className="row"><input type="checkbox" checked={v("google_tasks_sync") === "true"} onChange={(e) => set("google_tasks_sync", String(e.target.checked))} />
                <span>{t("Google Tasks 가져오기 (선택)")} <span className="small muted">— {t("켜고 저장한 뒤 계정을 다시 연결하면 tasks.readonly 권한을 추가로 요청합니다.")}</span></span></label>
              <p className="small muted">{t("클라이언트 ID·보안 비밀은 위쪽 ‘변경 사항 저장’으로 저장합니다. OAuth 토큰은 암호화하여 저장하며, 테스트 상태의 OAuth 앱은 7일마다 다시 연결해야 할 수 있습니다.")}</p>
            </div>
          </details>
        </section>

        <section className="card stack" aria-labelledby="sec-keys">
          <h2 id="sec-keys">{t("외부 데이터 API")}</h2>
          <div className="two-col" style={{ gap: 12 }}>
            {sec("kosha_api_key", t("KOSHA MSDS Open API 키 (공공데이터포털)"))}
            {sec("law_oc", t("국가법령정보센터 Open API 인증값 (OC)"))}
            {sec("semantic_scholar_api_key", t("Semantic Scholar API 키 (선택)"))}
            {sec("ncbi_api_key", t("NCBI(PubMed) API 키 (선택)"))}
            <label className="field"><span>{t("연락처 이메일 (선택)")}</span><input className="input" type="email" value={v("contact_email")} onChange={(e) => set("contact_email", e.target.value)} />
              <span>{t("OpenAlex·Crossref·PubMed 요청에 포함되어 더 안정적인 호출 한도(polite pool)를 받습니다. 입력하면 이 주소가 해당 서비스로 전송됩니다.")}</span></label>
            <label className="field"><span>{t("문헌 소스와 우선순위 (쉼표로 구분)")}</span><input className="input" value={v("literature_sources")} onChange={(e) => set("literature_sources", e.target.value)} />
              <span>openalex, arxiv, pubmed, crossref, semanticscholar</span></label>
          </div>
        </section>

        <section className="card stack" aria-labelledby="sec-profile">
          <h2 id="sec-profile">{t("추천 선호 프로필")}</h2>
          <ProfileEditor />
        </section>

        <section className="card stack" aria-labelledby="sec-lang">
          <h2 id="sec-lang">{t("언어")}</h2>
          <label className="field" style={{ maxWidth: 240 }}><span>{t("화면 언어")}</span>
            <select className="select" defaultValue={i18n.language} onChange={(e) => setLanguage(e.target.value)}>
              <option value="ko">한국어</option><option value="en">English (일부 번역)</option>
            </select></label>
        </section>
      </div>
      {confirmMsg && (
        <Modal title={t("외부 전송 확인")} onClose={() => setConfirmMsg(null)}>
          <p>{confirmMsg}</p>
          <div className="row" style={{ justifyContent: "flex-end" }}><button className="btn" onClick={() => setConfirmMsg(null)}>{t("취소")}</button>
            <button className="btn primary" onClick={() => save(true)}>{t("동의하고 저장")}</button></div>
        </Modal>
      )}
      <Toast msg={toast.msg} />
    </>
  );
}
