import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { api } from "../../api";
import { pv } from "../../pages/optimize/OptimizeCampaign";
import { useApi } from "../../hooks";
import { ErrorNote, Modal, Skeleton } from "../ui";

/** 연구 노트의 ‘실험 기록 필드’(조건·결과)를 실험 최적화 캠페인의 실험 한 건으로 보낸다. */
export default function SendNoteModal({ noteId, onClose }: { noteId: number; onClose: () => void }) {
  const { t } = useTranslation();
  const camps = useApi<any[]>("/optimize/campaigns");
  const [cid, setCid] = useState<number | null>(null);
  const [pv_, setPv] = useState<any>(null);
  const [params, setParams] = useState<Record<string, any>>({});
  const [err, setErr] = useState<string | null>(null);
  const [done, setDone] = useState<any>(null);
  const camp = (camps.data || []).find((c) => c.id === cid);
  useEffect(() => { if (!cid && camps.data?.length) setCid(camps.data[0].id); }, [camps.data, cid]);
  useEffect(() => {
    if (!cid) return;
    setPv(null); setErr(null);
    api.get(`/optimize/campaigns/${cid}/note-preview?note_id=${noteId}`).then((r) => { setPv(r); setParams(r.params); }).catch((e) => setErr(e.message));
  }, [cid, noteId]);
  const send = async () => {
    setErr(null);
    try { setDone(await api.post(`/optimize/campaigns/${cid}/from-note`, { note_id: noteId, params, outcomes: pv_.outcomes })); } catch (e: any) { setErr(e.message); }
  };
  return (
    <Modal title={t("실험 최적화로 보내기")} onClose={onClose}>
      {camps.loading ? <Skeleton /> : !(camps.data || []).length ? (
        <p>{t("캠페인이 없습니다.")} <Link to="/optimize/new">{t("새 캠페인 만들기")}</Link></p>
      ) : done ? (
        <div className="stack"><div className="notice">{t("실험 #{{n}}(으)로 추가했습니다({{s}}).", { n: done.seq, s: done.status === "completed" ? t("결과 포함 · 완료") : t("결과 없음 · 승인") })}</div>
          <Link className="btn primary" to={`/optimize/${cid}?tab=runs`}>{t("캠페인에서 보기")}</Link></div>
      ) : (
        <div className="stack">
          <label className="field"><span>{t("캠페인")}</span><select className="select" value={cid ?? ""} onChange={(e) => setCid(Number(e.target.value))}>
            {(camps.data || []).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</select></label>
          {err && <ErrorNote message={err} />}
          {!pv_ ? !err && <Skeleton /> : (
            <>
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
      )}
    </Modal>
  );
}
