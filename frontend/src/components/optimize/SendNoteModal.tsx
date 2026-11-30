import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useNavigate } from "react-router-dom";
import { api } from "../../api";
import { pv } from "../../pages/optimize/OptimizeCampaign";
import { useApi } from "../../hooks";
import { ErrorNote, Modal, Skeleton } from "../ui";

/** 연구 노트의 ‘실험 기록 필드’(조건·결과)를 실험 최적화로 보낸다.
 *  - 새 캠페인(빈 템플릿 기준): 노트 필드를 변수·결과값으로 나눈 설정 초안을 만들고, 사용자가 확인·보완한다.
 *  - 기존 캠페인에 추가: 캠페인 변수·결과값과 이름으로 짝지어 실험 한 건으로 넣는다. */
export default function SendNoteModal({ noteId, onClose }: { noteId: number; onClose: () => void }) {
  const { t } = useTranslation();
  const nav = useNavigate();
  const camps = useApi<any[]>("/optimize/campaigns");
  const cands = useApi<any[]>("/optimize/note-candidates");
  const [mode, setMode] = useState<"new" | "add" | null>(null);
  const [picked, setPicked] = useState<number[]>([noteId]);
  const hasCamps = (camps.data || []).length > 0;
  const me = (cands.data || []).find((c) => c.id === noteId);
  // 노트 필드와 이름이 겹치는 캠페인이 있을 때만 ‘기존 캠페인에 추가’를 기본으로, 아니면 새 캠페인(빈 템플릿)
  useEffect(() => {
    if (mode !== null || !camps.data || !cands.data) return;
    const norm = (x: string) => x.toLowerCase().replace(/[^0-9a-z가-힣]/g, "");
    const mine = new Set([...(me?.conditions || []), ...(me?.results || [])].map(norm));
    const fits = camps.data.some((c) => [...c.parameters, ...c.objectives.map((o: any) => o.name)].some((n: string) => mine.has(norm(n))));
    setMode(fits ? "add" : "new");
  }, [camps.data, cands.data]); // eslint-disable-line react-hooks/exhaustive-deps

  const others = (cands.data || []).filter((c) => c.id !== noteId && (!me || c.project_id === me.project_id));
  const toggle = (id: number) => setPicked(picked.includes(id) ? picked.filter((x) => x !== id) : [...picked, id]);

  return (
    <Modal title={t("실험 최적화로 보내기")} onClose={onClose}>
      {camps.loading || cands.loading || mode === null ? <Skeleton /> : (
        <div className="stack">
          <div className="send-modes" role="radiogroup" aria-label={t("보내는 방법")}>
            <label className={"send-mode" + (mode === "new" ? " on" : "")}>
              <input type="radio" name="send-mode" checked={mode === "new"} onChange={() => setMode("new")} />
              <span><strong>{t("새 캠페인 만들기")}</strong><span className="small muted">{t("빈 템플릿에서 시작해 노트 필드를 변수·결과값으로 나눠 줍니다")}</span></span>
            </label>
            <label className={"send-mode" + (mode === "add" ? " on" : "") + (!hasCamps ? " disabled" : "")}>
              <input type="radio" name="send-mode" checked={mode === "add"} disabled={!hasCamps} onChange={() => setMode("add")} />
              <span><strong>{t("기존 캠페인에 실험으로 추가")}</strong><span className="small muted">{hasCamps ? t("이미 변수·결과값이 정해진 캠페인") : t("아직 캠페인이 없습니다")}</span></span>
            </label>
          </div>

          {mode === "new" ? (
            <div className="stack">
              <ol className="small send-steps">
                <li>{t("노트의 ‘실험 조건’은 변수, ‘결과 수치’는 결과값으로 나눕니다(글자 값이 하나뿐인 조건은 고정 조건).")}</li>
                <li>{t("나눈 결과를 표로 보여 주며, 역할·종류·단위를 직접 바꿀 수 있습니다.")}</li>
                <li>{t("탐색 범위·목표 방향·예산 등 노트에 없는 정보를 채우면 캠페인이 만들어지고, 노트 데이터가 첫 실험 기록으로 들어갑니다.")}</li>
              </ol>
              {cands.loading ? <Skeleton lines={2} /> : others.length > 0 && (
                <fieldset className="send-notes">
                  <legend className="small">{t("같은 프로젝트의 다른 실험 노트도 함께 보내기(선택) — 노트 하나 = 실험 한 건")}</legend>
                  {others.slice(0, 12).map((n) => (
                    <label key={n.id} className="row small" style={{ gap: 6 }}>
                      <input type="checkbox" checked={picked.includes(n.id)} onChange={() => toggle(n.id)} />
                      <span className="grow">{n.title} <span className="muted">· {n.date} · {t("조건")} {n.conditions.length} / {t("결과")} {n.results.length}</span></span>
                    </label>
                  ))}
                </fieldset>
              )}
              <div className="row" style={{ justifyContent: "flex-end" }}>
                <button className="btn" onClick={onClose}>{t("취소")}</button>
                <button className="btn primary" onClick={() => nav(`/optimize/new?notes=${picked.join(",")}`)}>{t("노트 {{n}}개로 새 캠페인 시작", { n: picked.length })}</button>
              </div>
            </div>
          ) : <AddToCampaign noteId={noteId} camps={camps.data || []} onClose={onClose} />}
        </div>
      )}
    </Modal>
  );
}

function AddToCampaign({ noteId, camps, onClose }: { noteId: number; camps: any[]; onClose: () => void }) {
  const { t } = useTranslation();
  const [cid, setCid] = useState<number>(camps[0]?.id);
  const [pv_, setPv] = useState<any>(null);
  const [params, setParams] = useState<Record<string, any>>({});
  const [err, setErr] = useState<string | null>(null);
  const [done, setDone] = useState<any>(null);
  const camp = camps.find((c) => c.id === cid);
  useEffect(() => {
    if (!cid) return;
    setPv(null); setErr(null);
    api.get(`/optimize/campaigns/${cid}/note-preview?note_id=${noteId}`).then((r) => { setPv(r); setParams(r.params); }).catch((e) => setErr(e.message));
  }, [cid, noteId]);
  const send = async () => {
    setErr(null);
    try { setDone(await api.post(`/optimize/campaigns/${cid}/from-note`, { note_id: noteId, params, outcomes: pv_.outcomes })); } catch (e: any) { setErr(e.message); }
  };
  if (done) return (
    <div className="stack"><div className="notice">{t("실험 #{{n}}(으)로 추가했습니다({{s}}).", { n: done.seq, s: done.status === "completed" ? t("결과 포함 · 완료") : t("결과 없음 · 승인") })}</div>
      <Link className="btn primary" to={`/optimize/${cid}?tab=runs`}>{t("캠페인에서 보기")}</Link></div>
  );
  const matched = pv_ ? Object.keys(pv_.params).length + Object.keys(pv_.outcomes).length : 0;
  return (
    <div className="stack">
      <label className="field"><span>{t("캠페인")}</span><select className="select" value={cid ?? ""} onChange={(e) => setCid(Number(e.target.value))}>
        {camps.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</select></label>
      {err && <ErrorNote message={err} />}
      {!pv_ ? !err && <Skeleton /> : (
        <>
          {matched === 0 && <div className="notice warn">{t("이 캠페인의 변수·결과값과 이름이 같은 노트 필드가 없습니다. 이름이 다르면 직접 채우거나, ‘새 캠페인 만들기’를 고르세요.")}</div>}
          <p className="small muted" style={{ margin: 0 }}>{t("노트의 ‘실험 기록 필드’를 이름으로 짝지었습니다(단위가 다르면 변환). 빠진 변수는 직접 채우세요.")}</p>
          <div className="cfg-budget">{(camp ? camp.parameters : Object.keys(params)).map((name: string) => (
            <label key={name} className="field"><span>{name}{pv_.missing_params.includes(name) ? <span style={{ color: "var(--color-warning)" }}> · {t("노트에 없음")}</span> : null}</span>
              <input className="input" value={params[name] ?? ""} onChange={(e) => setParams({ ...params, [name]: e.target.value })} /></label>))}</div>
          <div className="small">{t("결과값")}: {Object.keys(pv_.outcomes).length ? Object.entries(pv_.outcomes).map(([k, v]) => `${k} ${pv(v)}`).join(", ") : t("없음(승인 상태로 추가)")}</div>
          {pv_.fixed_check?.map((f: any) => <div key={f.name} className={"small " + (f.same ? "muted" : "notice warn")}>{t("고정 조건")} {f.name}: {t("노트")} {pv(f.note)} / {t("캠페인")} {pv(f.campaign)} {f.same ? "✓" : t("— 다릅니다. 이 실험은 다른 실험계일 수 있습니다.")}</div>)}
          {pv_.unmatched.length > 0 && <div className="small muted">{t("짝짓지 못한 항목")}: {pv_.unmatched.map((u: any) => `${u.name}${u.why ? ` (${u.why})` : ""}`).join(", ")}</div>}
          <div className="row" style={{ justifyContent: "flex-end" }}><button className="btn" onClick={onClose}>{t("취소")}</button>
            <button className="btn primary" onClick={send}>{t("실험으로 추가")}</button></div>
        </>
      )}
    </div>
  );
}
