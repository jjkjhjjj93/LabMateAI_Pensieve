import { MouseEvent, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { fmt, fmtP, fmtT, fromK, fromPa, paOf, PUnit, sup, tLabel, TUnit } from "../../thermoUnits";
import { niceTicks, Swatch, Tooltip, useWidth } from "./frame";

export type Pt = { T: number; P: number };
export type Series = { key: string; label: string; source: string; estimated: boolean; points: Pt[] };
export type Diagram = {
  series: Series[]; points: { key: string; label: string; T: number; P: number }[];
  regions: { phase: string; label: string; T: number; P: number }[]; notes: string[]; available: boolean;
};

// 색은 곡선(대상)에 고정한다 — 데이터에 없는 곡선이 있어도 나머지 색이 바뀌지 않는다.
export const SERIES_COLOR: Record<string, string> = {
  vaporization: "var(--chart-series-1)", sublimation: "var(--chart-series-2)", melting: "var(--chart-series-3)",
};
const H = 400;
const M = { l: 64, r: 20, t: 14, b: 46 };

export default function PhaseDiagram({ d, tUnit, pUnit, mark, onPick }: {
  d: Diagram; tUnit: TUnit; pUnit: PUnit;
  mark?: { T: number; P: number; label: string } | null; onPick?: (T: number, P: number) => void;
}) {
  const { t } = useTranslation();
  const { ref, width } = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<{ x: number; y: number } | null>(null);
  const [table, setTable] = useState(false);

  const dom = useMemo(() => {
    const all: Pt[] = [...d.series.flatMap((s) => s.points), ...d.points];
    if (mark) all.push(mark);
    const Ts = all.map((p) => p.T), Ps = all.map((p) => p.P).filter((p) => p > 0);
    let t0 = Math.min(...Ts), t1 = Math.max(...Ts);
    const crit = d.points.find((p) => p.key === "critical");
    if (crit) { t1 = Math.max(t1, crit.T * 1.12); Ps.push(crit.P * 40); }  // 초임계 영역 이름표 자리
    const pad = (t1 - t0) * 0.04 || 10;
    t0 -= pad; t1 += pad;
    let l0 = Math.floor(Math.log10(Math.min(...Ps)) - 0.3), l1 = Math.ceil(Math.log10(Math.max(...Ps)) + 0.3);
    if (l1 - l0 < 2) { l0 -= 1; l1 += 1; }
    return { t0, t1, l0, l1 };
  }, [d, mark]);

  const iw = Math.max(width - M.l - M.r, 120), ih = H - M.t - M.b;
  const x = (T: number) => M.l + ((T - dom.t0) / (dom.t1 - dom.t0)) * iw;
  const y = (P: number) => M.t + (1 - (Math.log10(P) - dom.l0) / (dom.l1 - dom.l0)) * ih;
  const invX = (px: number) => dom.t0 + ((px - M.l) / iw) * (dom.t1 - dom.t0);
  const invY = (py: number) => 10 ** (dom.l0 + (1 - (py - M.t) / ih) * (dom.l1 - dom.l0));
  const path = (pts: Pt[]) => pts.filter((p) => p.P > 0).map((p, i) => `${i ? "L" : "M"}${x(p.T).toFixed(1)},${y(p.P).toFixed(1)}`).join("");

  // 축 눈금: 온도는 표시 단위로 깔끔하게, 압력은 표시 단위의 10의 거듭제곱
  const xTicks = niceTicks(fromK(dom.t0, tUnit), fromK(dom.t1, tUnit), Math.max(3, Math.floor(iw / 90)))
    .map((v) => ({ v, px: x(tUnit === "C" ? v + 273.15 : v) })).filter((k) => k.px >= M.l - 0.5 && k.px <= M.l + iw + 0.5);
  const unitPa = paOf(pUnit);
  const yTicks: { label: string; px: number }[] = [];
  const e0 = Math.ceil(dom.l0 - Math.log10(unitPa)), e1 = Math.floor(dom.l1 - Math.log10(unitPa));
  const stepE = Math.max(1, Math.ceil((e1 - e0) / 8));
  for (let e = e0; e <= e1; e += stepE) {
    yTicks.push({ label: e >= -2 && e <= 4 ? fmt(10 ** e) : `10${sup(e)}`, px: y(10 ** e * unitPa) });
  }

  const inside = (px: number, py: number) => px >= M.l && px <= M.l + iw && py >= M.t && py <= M.t + ih;
  const pos = (e: MouseEvent<SVGSVGElement>) => {
    const r = e.currentTarget.getBoundingClientRect();
    return { x: e.clientX - r.left, y: e.clientY - r.top };
  };
  // 커서 온도에서 각 곡선의 압력(로그 보간). 융해 곡선처럼 거의 수직인 곡선은 커서와 가장 가까운 점.
  const readout = hover ? d.series.map((s) => {
    const T = invX(hover.x);
    const pts = s.points;
    let best: Pt | null = null;
    for (let i = 0; i < pts.length - 1; i++) {
      const a = pts[i], b = pts[i + 1];
      if ((a.T - T) * (b.T - T) <= 0 && a.T !== b.T) {
        const f = (T - a.T) / (b.T - a.T);
        const P = 10 ** (Math.log10(a.P) + f * (Math.log10(b.P) - Math.log10(a.P)));
        if (!best || Math.abs(y(P) - hover.y) < Math.abs(y(best.P) - hover.y)) best = { T, P };
      }
    }
    return { s, p: best };
  }).filter((r) => r.p) : [];

  const regionLabels = d.regions.map((r) => ({ ...r, px: x(r.T), py: y(r.P) }))
    .filter((r) => r.px > M.l + 20 && r.px < M.l + iw - 20 && r.py > M.t + 12 && r.py < M.t + ih - 8);
  // 곡선 이름표: 끝점은 삼중점·임계점과 겹치므로 곡선 중간에 둔다(융해 곡선은 위쪽 끝)
  const ends = d.series.map((s) => {
    const f = s.key === "vaporization" ? 0.55 : s.key === "sublimation" ? 0.3 : 1;
    const p = s.points[Math.min(s.points.length - 1, Math.round((s.points.length - 1) * f))];
    const dx = s.key === "vaporization" ? -8 : 8, dy = s.key === "vaporization" ? -10 : s.key === "sublimation" ? 14 : -6;
    return { s, px: x(p.T), py: y(p.P), dx, dy, anchor: (s.key === "vaporization" ? "end" : "start") as "end" | "start" };
  });

  return (
    <div className="chart" ref={ref}>
      <div className="row" style={{ justifyContent: "space-between" }}>
        <div className="chart-legend" aria-label={t("범례")}>
          {d.series.map((s) => <span key={s.key}><Swatch color={SERIES_COLOR[s.key]} dashed={s.estimated} />{t(s.label)}{s.estimated && <span className="muted">({t("추정")})</span>}</span>)}
          <span><svg width="12" height="12" aria-hidden="true"><circle cx="6" cy="6" r="4" fill="var(--color-text)" stroke="#fff" strokeWidth="2" /></svg>{t("삼중점·임계점")}</span>
        </div>
        <button className="btn sm ghost" onClick={() => setTable(!table)} aria-pressed={table}>{table ? t("그래프 보기") : t("데이터 표 보기")}</button>
      </div>
      {table ? <DataTable d={d} tUnit={tUnit} pUnit={pUnit} /> : (
        <svg height={H} role="img" aria-label={t("압력–온도 상평형도")}
          onPointerMove={(e) => { const p = pos(e); setHover(inside(p.x, p.y) ? p : null); }} onPointerLeave={() => setHover(null)}
          onClick={(e) => { const p = pos(e); if (onPick && inside(p.x, p.y)) onPick(invX(p.x), invY(p.y)); }}
          style={{ cursor: onPick ? "crosshair" : undefined }}>
          <defs><clipPath id="pd-clip"><rect x={M.l} y={M.t} width={iw} height={ih} /></clipPath></defs>
          {yTicks.map((k) => <g className="tick" key={k.label + k.px}><line x1={M.l} x2={M.l + iw} y1={k.px} y2={k.px} /><text x={M.l - 8} y={k.px + 4} textAnchor="end">{k.label}</text></g>)}
          {xTicks.map((k) => <g className="tick" key={k.v}><line x1={k.px} x2={k.px} y1={M.t} y2={M.t + ih} /><text x={k.px} y={M.t + ih + 16} textAnchor="middle">{fmt(k.v, 6)}</text></g>)}
          <line x1={M.l} x2={M.l + iw} y1={M.t + ih} y2={M.t + ih} stroke="var(--chart-axis)" />
          <line x1={M.l} x2={M.l} y1={M.t} y2={M.t + ih} stroke="var(--chart-axis)" />
          <text className="axis-title" x={M.l + iw / 2} y={H - 6} textAnchor="middle">{t("온도")} ({tLabel(tUnit)})</text>
          <text className="axis-title" transform={`translate(14 ${M.t + ih / 2}) rotate(-90)`} textAnchor="middle">{t("압력")} ({pUnit}, {t("로그 눈금")})</text>
          <g clipPath="url(#pd-clip)">
            {regionLabels.map((r) => <text key={r.phase} className="region" x={r.px} y={r.py} textAnchor="middle">{t(r.label)}</text>)}
            {d.series.map((s) => <path key={s.key} d={path(s.points)} fill="none" stroke={SERIES_COLOR[s.key]} strokeWidth="2"
              strokeLinejoin="round" strokeLinecap="round" strokeDasharray={s.estimated ? "6 4" : undefined} />)}
            {ends.map((e) => e.px > M.l && e.px < M.l + iw && e.py > M.t && e.py < M.t + ih && (
              <text key={e.s.key} className="ink" x={e.px + e.dx} y={Math.max(e.py + e.dy, M.t + 10)}
                textAnchor={e.anchor === "start" && e.px + 90 > M.l + iw ? "end" : e.anchor} fontSize="11.5">{t(e.s.label.split(" (")[0])}</text>
            ))}
          </g>
          {d.points.map((p) => (
            <g key={p.key}>
              <circle cx={x(p.T)} cy={y(p.P)} r="5" fill="var(--color-text)" stroke="#fff" strokeWidth="2" />
              <text className="ink" x={x(p.T) + (p.key === "critical" ? 0 : 8)} y={y(p.P) + (p.key === "critical" ? 18 : 14)}
                textAnchor={p.key === "critical" ? "middle" : "start"} fontSize="11.5">{t(p.label)}</text>
            </g>
          ))}
          {mark && mark.P > 0 && (
            <g>
              <circle cx={x(mark.T)} cy={y(mark.P)} r="6.5" fill="var(--chart-mark)" stroke="#fff" strokeWidth="2.5" />
              <text className="ink" x={x(mark.T) + (x(mark.T) > M.l + iw * 0.7 ? -10 : 10)} y={y(mark.P) - 10}
                textAnchor={x(mark.T) > M.l + iw * 0.7 ? "end" : "start"} fontWeight="600" fontSize="12">{mark.label}</text>
            </g>
          )}
          {hover && <g pointerEvents="none">
            <line x1={hover.x} x2={hover.x} y1={M.t} y2={M.t + ih} stroke="var(--chart-axis)" strokeDasharray="3 3" />
            <line x1={M.l} x2={M.l + iw} y1={hover.y} y2={hover.y} stroke="var(--chart-axis)" strokeDasharray="3 3" />
            {readout.map((r) => <circle key={r.s.key} cx={hover.x} cy={y(r.p!.P)} r="4" fill={SERIES_COLOR[r.s.key]} stroke="#fff" strokeWidth="2" />)}
          </g>}
        </svg>
      )}
      {!table && hover && (
        <Tooltip x={hover.x} y={hover.y} width={width}>
          <div><strong>{fmtT(invX(hover.x), tUnit)}</strong> · {fmtP(invY(hover.y), pUnit)}</div>
          {readout.map((r) => <div key={r.s.key}><span className="sw" style={{ borderColor: SERIES_COLOR[r.s.key] }} />{t(r.s.label.split(" (")[0])}: {fmtP(r.p!.P, pUnit)}</div>)}
          {onPick && <div className="muted small">{t("클릭하면 이 조건의 상을 판정합니다")}</div>}
        </Tooltip>
      )}
    </div>
  );
}

function DataTable({ d, tUnit, pUnit }: { d: Diagram; tUnit: TUnit; pUnit: PUnit }) {
  const { t } = useTranslation();
  const rows = [
    ...d.points.map((p) => ({ k: t(p.label), T: p.T, P: p.P })),
    ...d.series.flatMap((s) => s.points.filter((_, i) => i % Math.max(1, Math.floor(s.points.length / 12)) === 0 || i === s.points.length - 1)
      .map((p) => ({ k: t(s.label.split(" (")[0]) + (s.estimated ? ` (${t("추정")})` : ""), T: p.T, P: p.P }))),
  ];
  return (
    <div className="table-wrap" style={{ maxHeight: H }}><table className="table num">
      <caption className="sr-only">{t("상평형 곡선 데이터")}</caption>
      <thead><tr><th>{t("구분")}</th><th>{t("온도")} ({tLabel(tUnit)})</th><th>{t("압력")} ({pUnit})</th></tr></thead>
      <tbody>{rows.map((r, i) => <tr key={i}><td>{r.k}</td><td>{fmt(fromK(r.T, tUnit), 6)}</td><td>{fmt(fromPa(r.P, pUnit), 5)}</td></tr>)}</tbody>
    </table></div>
  );
}
