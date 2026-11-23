import { PointerEvent, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { fmt, fromK, tLabel, TUnit } from "../../thermoUnits";
import { niceTicks, Swatch, Tooltip, useWidth } from "./frame";

export type CurvePt = { T: number; dG0: number; dG: number; dH: number; extrapolated: boolean };
const H = 320;
const M = { l: 64, r: 20, t: 14, b: 46 };

/** 반응 깁스 에너지의 온도 의존성. 외삽 구간은 점선. */
export default function GibbsChart({ curve, T, tUnit, showP, crossings }: {
  curve: CurvePt[]; T: number; tUnit: TUnit; showP: boolean; crossings: { T: number; extrapolated: boolean }[];
}) {
  const { t } = useTranslation();
  const { ref, width } = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<number | null>(null);
  const [table, setTable] = useState(false);
  type Key = "dG0" | "dG";
  const series: { key: Key; label: string; color: string }[] = [
    { key: "dG0", label: "ΔG° (표준, 1 bar)", color: "var(--chart-series-1)" },
    ...(showP ? [{ key: "dG" as Key, label: "ΔG (입력한 압력)", color: "var(--chart-series-2)" }] : []),
  ];

  const dom = useMemo(() => {
    const vals = curve.flatMap((c) => [c.dG0 / 1e3, ...(showP ? [c.dG / 1e3] : [])]).concat(0);
    let lo = Math.min(...vals), hi = Math.max(...vals);
    const pad = (hi - lo) * 0.08 || 5;
    lo -= pad; hi += pad;
    return { t0: curve[0].T, t1: curve[curve.length - 1].T, lo, hi };
  }, [curve, showP]);
  const iw = Math.max(width - M.l - M.r, 120), ih = H - M.t - M.b;
  const x = (T: number) => M.l + ((T - dom.t0) / (dom.t1 - dom.t0)) * iw;
  const y = (kJ: number) => M.t + (1 - (kJ - dom.lo) / (dom.hi - dom.lo)) * ih;

  // 외삽 여부가 바뀌는 곳에서 끊어 실선/점선으로 나눠 그린다
  const segments = (key: "dG0" | "dG") => {
    const out: { d: string; ex: boolean }[] = [];
    let cur: string[] = [], ex = curve[0]?.extrapolated ?? false;
    curve.forEach((c, i) => {
      const pt = `${x(c.T).toFixed(1)},${y(c[key] / 1e3).toFixed(1)}`;
      if (i > 0 && c.extrapolated !== ex) {
        cur.push(pt); out.push({ d: "M" + cur.join("L"), ex }); cur = [pt]; ex = c.extrapolated;
      } else cur.push(pt);
    });
    if (cur.length > 1) out.push({ d: "M" + cur.join("L"), ex });
    return out;
  };
  const xTicks = niceTicks(fromK(dom.t0, tUnit), fromK(dom.t1, tUnit), Math.max(3, Math.floor(iw / 90)))
    .map((v) => ({ v, px: x(tUnit === "C" ? v + 273.15 : v) })).filter((k) => k.px >= M.l - 0.5 && k.px <= M.l + iw + 0.5);
  const yTicks = niceTicks(dom.lo, dom.hi, 6);
  const near = hover === null ? null : curve.reduce((a, b) => (Math.abs(x(b.T) - hover) < Math.abs(x(a.T) - hover) ? b : a));
  const anyEx = curve.some((c) => c.extrapolated);
  const onMove = (e: PointerEvent<SVGSVGElement>) => {
    const px = e.clientX - e.currentTarget.getBoundingClientRect().left;
    setHover(px >= M.l && px <= M.l + iw ? px : null);
  };

  return (
    <div className="chart" ref={ref}>
      <div className="row" style={{ justifyContent: "space-between" }}>
        <div className="chart-legend">
          {series.map((s) => <span key={s.key}><Swatch color={s.color} />{t(s.label)}</span>)}
          {anyEx && <span><Swatch color="var(--color-text-muted)" dashed />{t("열용량 외삽 구간")}</span>}
        </div>
        <button className="btn sm ghost" onClick={() => setTable(!table)} aria-pressed={table}>{table ? t("그래프 보기") : t("데이터 표 보기")}</button>
      </div>
      {table ? (
        <div className="table-wrap" style={{ maxHeight: H }}><table className="table num">
          <thead><tr><th>{t("온도")} ({tLabel(tUnit)})</th><th>ΔH (kJ/mol)</th><th>ΔG° (kJ/mol)</th>{showP && <th>ΔG (kJ/mol)</th>}<th>{t("외삽")}</th></tr></thead>
          <tbody>{curve.map((c) => <tr key={c.T}><td>{fmt(fromK(c.T, tUnit), 5)}</td><td>{fmt(c.dH / 1e3, 4)}</td><td>{fmt(c.dG0 / 1e3, 4)}</td>{showP && <td>{fmt(c.dG / 1e3, 4)}</td>}<td>{c.extrapolated ? "예" : ""}</td></tr>)}</tbody>
        </table></div>
      ) : (
        <svg height={H} role="img" aria-label={t("온도에 따른 반응 깁스 에너지")} onPointerMove={onMove} onPointerLeave={() => setHover(null)}>
          {yTicks.map((v) => <g className="tick" key={v}><line x1={M.l} x2={M.l + iw} y1={y(v)} y2={y(v)} /><text x={M.l - 8} y={y(v) + 4} textAnchor="end">{fmt(v, 4)}</text></g>)}
          {xTicks.map((k) => <g className="tick" key={k.v}><line x1={k.px} x2={k.px} y1={M.t} y2={M.t + ih} /><text x={k.px} y={M.t + ih + 16} textAnchor="middle">{fmt(k.v, 6)}</text></g>)}
          <line x1={M.l} x2={M.l + iw} y1={y(0)} y2={y(0)} stroke="var(--color-text)" strokeWidth="1" />
          <text className="ink" x={M.l + iw - 4} y={y(0) - 5} textAnchor="end" fontSize="11">ΔG = 0</text>
          <line x1={M.l} x2={M.l + iw} y1={M.t + ih} y2={M.t + ih} stroke="var(--chart-axis)" />
          <text className="axis-title" x={M.l + iw / 2} y={H - 6} textAnchor="middle">{t("온도")} ({tLabel(tUnit)})</text>
          <text className="axis-title" transform={`translate(14 ${M.t + ih / 2}) rotate(-90)`} textAnchor="middle">ΔG (kJ/mol)</text>
          {series.map((s) => segments(s.key).map((g, i) => <path key={s.key + i} d={g.d} fill="none" stroke={s.color} strokeWidth="2"
            strokeLinejoin="round" strokeLinecap="round" strokeDasharray={g.ex ? "6 4" : undefined} />))}
          {crossings.map((c) => (
            <g key={c.T}>
              <circle cx={x(c.T)} cy={y(0)} r="4.5" fill="var(--color-text)" stroke="#fff" strokeWidth="2" />
              <text className="ink" x={x(c.T)} y={y(0) + 18} textAnchor="middle" fontSize="11">{fmt(fromK(c.T, tUnit), 4)} {tLabel(tUnit)}{c.extrapolated ? "*" : ""}</text>
            </g>
          ))}
          {T >= dom.t0 && T <= dom.t1 && <line x1={x(T)} x2={x(T)} y1={M.t} y2={M.t + ih} stroke="var(--chart-mark)" strokeWidth="1.5" />}
          {T >= dom.t0 && T <= dom.t1 && <text className="ink" x={x(T) + 5} y={M.t + 12} fontSize="11.5" fontWeight="600">{t("반응 온도")}</text>}
          {near && <g pointerEvents="none">
            <line x1={x(near.T)} x2={x(near.T)} y1={M.t} y2={M.t + ih} stroke="var(--chart-axis)" strokeDasharray="3 3" />
            {series.map((s) => <circle key={s.key} cx={x(near.T)} cy={y(near[s.key] / 1e3)} r="4" fill={s.color} stroke="#fff" strokeWidth="2" />)}
          </g>}
        </svg>
      )}
      {!table && near && hover !== null && (
        <Tooltip x={hover} y={y(near.dG0 / 1e3)} width={width}>
          <div><strong>{fmt(fromK(near.T, tUnit), 5)} {tLabel(tUnit)}</strong>{near.extrapolated && <span className="muted"> · {t("외삽")}</span>}</div>
          {series.map((s) => <div key={s.key}><span className="sw" style={{ borderColor: s.color }} />{t(s.label)}: {fmt(near[s.key] / 1e3, 4)} kJ/mol</div>)}
          <div className="muted">ΔH: {fmt(near.dH / 1e3, 4)} kJ/mol</div>
        </Tooltip>
      )}
      {crossings.some((c) => c.extrapolated) && <p className="small muted">* {t("열용량 외삽 구간에서 구한 값입니다.")}</p>}
    </div>
  );
}
