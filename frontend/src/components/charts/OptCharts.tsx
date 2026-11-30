// 실험 최적화 차트: 수렴(계단선), 산점도(예측 대 실측·Pareto·설계 분포), 부분 의존도(평균 + 95 % 구간), 2D 등고선(히트맵).
// 색: 검증된 범주 팔레트(--chart-series-1/2/3)를 대상(엔티티)에 고정해 쓰고, 등고선은 단일 색상(파랑) 밝기 단계만 쓴다.
// 값·라벨은 항상 텍스트 색. 모든 차트에 마우스 툴팁이 있고, 표로 보기를 함께 둔다.
import { ReactNode, useMemo, useState } from "react";
import { niceTicks, Tooltip, useWidth } from "./frame";

const M = { l: 58, r: 16, t: 14, b: 42 };
export const fmt = (v: number | null | undefined, d = 3) => (v == null || !isFinite(v) ? "—" : Math.abs(v) >= 1000 || Math.abs(v) < 0.01 && v !== 0 ? v.toPrecision(d) : Number(v.toPrecision(d + 1)).toString());

function scale(lo: number, hi: number, a: number, b: number) {
  const d = hi - lo || 1;
  return (v: number) => a + ((v - lo) / d) * (b - a);
}
function extent(vals: number[], pad = 0.05): [number, number] {
  const f = vals.filter((v) => isFinite(v));
  if (!f.length) return [0, 1];
  let lo = Math.min(...f), hi = Math.max(...f);
  if (lo === hi) { lo -= 1; hi += 1; }
  const p = (hi - lo) * pad;
  return [lo - p, hi + p];
}

function Axes({ w, h, x, y, xt, yt, xLabel, yLabel, xFmt }: {
  w: number; h: number; x: (v: number) => number; y: (v: number) => number; xt: number[]; yt: number[]; xLabel: string; yLabel: string;
  xFmt?: (v: number) => string;
}) {
  return (
    <g>
      {yt.map((v) => (
        <g key={"y" + v} className="tick"><line x1={M.l} x2={w - M.r} y1={y(v)} y2={y(v)} /><text x={M.l - 6} y={y(v) + 4} textAnchor="end">{fmt(v)}</text></g>
      ))}
      {xt.map((v) => (
        <text key={"x" + v} x={x(v)} y={h - M.b + 16} textAnchor="middle">{xFmt ? xFmt(v) : fmt(v)}</text>
      ))}
      <line x1={M.l} x2={w - M.r} y1={h - M.b} y2={h - M.b} stroke="var(--chart-axis)" />
      <text className="axis-title" x={(M.l + w - M.r) / 2} y={h - 6} textAnchor="middle">{xLabel}</text>
      <text className="axis-title" transform={`translate(14 ${(M.t + h - M.b) / 2}) rotate(-90)`} textAnchor="middle">{yLabel}</text>
    </g>
  );
}

export function TableView({ head, rows }: { head: string[]; rows: (string | number | null | undefined)[][] }) {
  return (
    <details className="chart-table">
      <summary className="small muted">표로 보기</summary>
      <div className="table-wrap" style={{ maxHeight: 260 }}>
        <table className="table small"><thead><tr>{head.map((h) => <th key={h}>{h}</th>)}</tr></thead>
          <tbody>{rows.map((r, i) => <tr key={i}>{r.map((c, j) => <td key={j}>{typeof c === "number" ? fmt(c, 4) : c ?? "—"}</td>)}</tr>)}</tbody></table>
      </div>
    </details>
  );
}

export function Legend({ items }: { items: { label: string; color: string; kind?: "line" | "dot" | "band" | "ring" }[] }) {
  return (
    <div className="chart-legend small">
      {items.map((it) => (
        <span key={it.label}>
          <svg width="18" height="10" aria-hidden="true">
            {it.kind === "dot" ? <circle cx="9" cy="5" r="4" fill={it.color} /> :
              it.kind === "ring" ? <circle cx="9" cy="5" r="4" fill="var(--color-surface)" stroke={it.color} strokeWidth="2" /> :
                it.kind === "band" ? <rect x="1" y="1" width="16" height="8" rx="2" fill={it.color} opacity="0.25" /> :
                  <line x1="1" y1="5" x2="17" y2="5" stroke={it.color} strokeWidth="2" strokeLinecap="round" />}
          </svg>{it.label}
        </span>
      ))}
    </div>
  );
}

/** 수렴 그래프: 실험 횟수에 따른 누적 최고값(계단선) + 각 실험 측정값(회색 점). */
export function ConvergenceChart({ data, yLabel, metric }: { data: { n: number; seq?: number; value: number | null; best: number | null }[]; yLabel: string; metric?: string }) {
  const { ref, width } = useWidth<HTMLDivElement>();
  const h = 240;
  const [hover, setHover] = useState<number | null>(null);
  const pts = data.filter((d) => d.best != null);
  const ys = [...pts.map((d) => d.best as number), ...data.filter((d) => d.value != null).map((d) => d.value as number)];
  const [y0, y1] = extent(ys);
  const x = scale(1, Math.max(2, data.length), M.l + 6, width - M.r - 6);
  const y = scale(y0, y1, h - M.b, M.t);
  const path = pts.map((d, i) => `${i ? "H" + x(d.n) + "V" : "M" + x(d.n) + ","}${y(d.best as number)}`).join("");
  const hv = hover != null ? data[hover] : null;
  return (
    <div className="chart" ref={ref}>
      <Legend items={[{ label: metric === "hypervolume" ? "누적 hypervolume" : "누적 최고값", color: "var(--chart-series-1)" },
        ...(metric === "hypervolume" ? [] : [{ label: "각 실험 측정값", color: "var(--chart-axis)", kind: "dot" as const }])]} />
      <svg height={h} onMouseLeave={() => setHover(null)} onMouseMove={(e) => {
        const r = (e.currentTarget as SVGSVGElement).getBoundingClientRect();
        const n = Math.round(1 + ((e.clientX - r.left - M.l - 6) / (width - M.l - M.r - 12)) * (Math.max(2, data.length) - 1));
        setHover(Math.min(data.length - 1, Math.max(0, n - 1)));
      }}>
        <Axes w={width} h={h} x={x} y={y} xt={niceTicks(1, Math.max(2, data.length), 6).filter((v) => Number.isInteger(v))} yt={niceTicks(y0, y1, 5)} xLabel="완료한 실험 수" yLabel={yLabel} />
        {data.map((d) => d.value != null && <circle key={d.n} cx={x(d.n)} cy={y(d.value)} r={3.5} fill="var(--chart-axis)" />)}
        <path d={path} fill="none" stroke="var(--chart-series-1)" strokeWidth={2} />
        {hv && <line x1={x(hv.n)} x2={x(hv.n)} y1={M.t} y2={h - M.b} stroke="var(--chart-axis)" strokeDasharray="3 3" />}
        {hv && hv.best != null && <circle cx={x(hv.n)} cy={y(hv.best)} r={5} fill="var(--chart-series-1)" stroke="var(--color-surface)" strokeWidth={2} />}
      </svg>
      {hv && <Tooltip x={x(hv.n)} y={y(hv.best ?? hv.value ?? 0)} width={width}>
        <strong>{hv.n}번째 완료{hv.seq ? ` (실험 #${hv.seq})` : ""}</strong><br />
        {hv.value != null && <>측정값 {fmt(hv.value, 4)}<br /></>}{metric === "hypervolume" ? "hypervolume" : "누적 최고"} {fmt(hv.best, 4)}
      </Tooltip>}
      <TableView head={["완료 순서", "실험", "측정값", metric === "hypervolume" ? "hypervolume" : "누적 최고"]} rows={data.map((d) => [d.n, d.seq ? `#${d.seq}` : "", d.value, d.best])} />
    </div>
  );
}

export type SPoint = { x: number; y: number; ex?: number; ey?: number; label: string; group: string; detail?: ReactNode };

/** 산점도. groups: 그룹 이름 → 색·모양. diagonal: y = x 기준선(예측 대 실측). */
export function ScatterChart({ points, xLabel, yLabel, groups, diagonal, height = 260, connect }: {
  points: SPoint[]; xLabel: string; yLabel: string; groups: Record<string, { color: string; ring?: boolean; label: string }>;
  diagonal?: boolean; height?: number; connect?: string;
}) {
  const { ref, width } = useWidth<HTMLDivElement>();
  const h = height;
  const [hover, setHover] = useState<number | null>(null);
  const xs = points.flatMap((p) => [p.x - (p.ex ?? 0), p.x + (p.ex ?? 0)]);
  const ysv = points.flatMap((p) => [p.y - (p.ey ?? 0), p.y + (p.ey ?? 0)]);
  let [x0, x1] = extent(xs), [y0, y1] = extent(ysv);
  if (diagonal) { const lo = Math.min(x0, y0), hi = Math.max(x1, y1); x0 = y0 = lo; x1 = y1 = hi; }
  const x = scale(x0, x1, M.l, width - M.r), y = scale(y0, y1, h - M.b, M.t);
  const line = connect ? points.filter((p) => p.group === connect).sort((a, b) => a.x - b.x) : [];
  const hp = hover != null ? points[hover] : null;
  return (
    <div className="chart" ref={ref}>
      <Legend items={Object.entries(groups).filter(([g]) => points.some((p) => p.group === g)).map(([, v]) => ({ label: v.label, color: v.color, kind: v.ring ? "ring" : "dot" }))} />
      <svg height={h} onMouseLeave={() => setHover(null)}>
        <Axes w={width} h={h} x={x} y={y} xt={niceTicks(x0, x1, 6)} yt={niceTicks(y0, y1, 5)} xLabel={xLabel} yLabel={yLabel} />
        {diagonal && <line x1={x(x0)} y1={y(y0)} x2={x(x1)} y2={y(y1)} stroke="var(--chart-axis)" strokeDasharray="4 4" />}
        {line.length > 1 && <path d={line.map((p, i) => `${i ? "L" : "M"}${x(p.x)},${y(p.y)}`).join("")} fill="none" stroke={groups[connect!].color} strokeWidth={2} opacity={0.6} />}
        {points.map((p, i) => {
          const g = groups[p.group] || { color: "var(--chart-axis)" };
          return (
            <g key={i}>
              {p.ey ? <line x1={x(p.x)} x2={x(p.x)} y1={y(p.y - p.ey)} y2={y(p.y + p.ey)} stroke={g.color} strokeWidth={1.5} opacity={0.5} /> : null}
              {p.ex ? <line x1={x(p.x - p.ex)} x2={x(p.x + p.ex)} y1={y(p.y)} y2={y(p.y)} stroke={g.color} strokeWidth={1.5} opacity={0.5} /> : null}
              <circle cx={x(p.x)} cy={y(p.y)} r={hover === i ? 6.5 : 5} fill={g.ring ? "var(--color-surface)" : g.color}
                stroke={g.ring ? g.color : "var(--color-surface)"} strokeWidth={2} />
              <circle cx={x(p.x)} cy={y(p.y)} r={12} fill="transparent" onMouseEnter={() => setHover(i)} />
            </g>
          );
        })}
      </svg>
      {hp && <Tooltip x={x(hp.x)} y={y(hp.y)} width={width}><strong>{hp.label}</strong><br />{xLabel}: {fmt(hp.x, 4)}{hp.ex ? ` ± ${fmt(hp.ex, 3)}` : ""}<br />{yLabel}: {fmt(hp.y, 4)}{hp.ey ? ` ± ${fmt(hp.ey, 3)}` : ""}{hp.detail && <><br />{hp.detail}</>}</Tooltip>}
      <TableView head={["점", "구분", xLabel, yLabel]} rows={points.map((p) => [p.label, groups[p.group]?.label ?? p.group, p.x, p.y])} />
    </div>
  );
}

/** 부분 의존도: 한 변수만 바꿀 때 예측 평균(선)과 95 % 구간(띠). 범주·이산은 점 + 오차 막대. */
export function PDChart({ pd, yLabel }: { pd: { name: string; type: string; unit: string; x: (number | string)[]; mean: number[]; lower: number[]; upper: number[]; best: any; window: any[] }; yLabel: string }) {
  const { ref, width } = useWidth<HTMLDivElement>(320);
  const h = 200;
  const [hover, setHover] = useState<number | null>(null);
  const cat = pd.type === "categorical" || pd.type === "discrete";
  const n = pd.x.length;
  const xv = (i: number) => (cat ? i : Number(pd.x[i]));
  const [x0, x1] = cat ? [-0.5, n - 0.5] : [Number(pd.x[0]), Number(pd.x[n - 1])];
  const [y0, y1] = extent([...pd.lower, ...pd.upper]);
  const x = scale(x0, x1, M.l, width - M.r), y = scale(y0, y1, h - M.b, M.t);
  const band = cat ? "" : pd.x.map((_, i) => `${i ? "L" : "M"}${x(xv(i))},${y(pd.upper[i])}`).join("") + pd.x.map((_, i) => `L${x(xv(n - 1 - i))},${y(pd.lower[n - 1 - i])}`).join("") + "Z";
  const win = !cat && pd.window?.length === 2 ? pd.window.map(Number) : null;
  const hv = hover;
  return (
    <div className="chart" ref={ref}>
      <svg height={h} onMouseLeave={() => setHover(null)} onMouseMove={(e) => {
        const r = (e.currentTarget as SVGSVGElement).getBoundingClientRect();
        const px = e.clientX - r.left;
        let bi = 0, bd = Infinity;
        pd.x.forEach((_, i) => { const d = Math.abs(x(xv(i)) - px); if (d < bd) { bd = d; bi = i; } });
        setHover(bi);
      }}>
        {win && <rect x={x(win[0])} width={Math.max(2, x(win[1]) - x(win[0]))} y={M.t} height={h - M.b - M.t} fill="var(--chart-series-3)" opacity={0.12} />}
        <Axes w={width} h={h} x={x} y={y} xt={cat ? pd.x.map((_, i) => i) : niceTicks(x0, x1, 5)} yt={niceTicks(y0, y1, 4)}
          xLabel={pd.name + (pd.unit ? ` (${pd.unit})` : "")} yLabel={yLabel} xFmt={cat ? (v) => String(pd.x[v]) : undefined} />
        {!cat && <path d={band} fill="var(--chart-series-1)" opacity={0.16} />}
        {!cat && <path d={pd.x.map((_, i) => `${i ? "L" : "M"}${x(xv(i))},${y(pd.mean[i])}`).join("")} fill="none" stroke="var(--chart-series-1)" strokeWidth={2} />}
        {cat && pd.x.map((_, i) => (
          <g key={i}><line x1={x(i)} x2={x(i)} y1={y(pd.lower[i])} y2={y(pd.upper[i])} stroke="var(--chart-series-1)" strokeWidth={2} opacity={0.4} />
            <circle cx={x(i)} cy={y(pd.mean[i])} r={5} fill="var(--chart-series-1)" stroke="var(--color-surface)" strokeWidth={2} /></g>
        ))}
        {pd.best != null && (() => { const bi = pd.x.findIndex((v) => String(v) === String(pd.best)); const bx = cat ? bi : Number(pd.best);
          return bi >= 0 || !cat ? <line x1={x(bx)} x2={x(bx)} y1={M.t} y2={h - M.b} stroke="var(--chart-mark)" strokeWidth={1.5} strokeDasharray="4 3" /> : null; })()}
        {hv != null && <circle cx={x(xv(hv))} cy={y(pd.mean[hv])} r={5} fill="var(--chart-series-1)" stroke="var(--color-surface)" strokeWidth={2} />}
      </svg>
      {hv != null && <Tooltip x={x(xv(hv))} y={y(pd.mean[hv])} width={width}><strong>{pd.name} = {typeof pd.x[hv] === "number" ? fmt(pd.x[hv] as number, 4) : pd.x[hv]}</strong><br />예측 {fmt(pd.mean[hv], 4)}<br />95 % 구간 {fmt(pd.lower[hv], 3)} ~ {fmt(pd.upper[hv], 3)}</Tooltip>}
    </div>
  );
}

/** 2D 등고선(히트맵): 중요 변수 두 개에 대한 예측 평균. 단일 색상(파랑) 밝기 단계. */
export function Heatmap({ c, zLabel, mode }: { c: any; zLabel: string; mode: "mean" | "sd" }) {
  const { ref, width } = useWidth<HTMLDivElement>();
  const z: number[][] = c[mode];
  const n = z.length;
  const h = Math.min(360, Math.max(220, width * 0.55));
  const [hover, setHover] = useState<[number, number] | null>(null);
  const flat = z.flat();
  const lo = Math.min(...flat), hi = Math.max(...flat);
  const t = (v: number) => (hi > lo ? (v - lo) / (hi - lo) : 0.5);
  const color = (v: number) => `color-mix(in oklab, var(--chart-series-1) ${Math.round(8 + 87 * t(v))}%, var(--color-surface))`;
  const xs = c.x.values as number[], ys = c.y.values as number[];
  const cw = (width - M.r - 56 - M.l) / n, ch = (h - M.b - M.t) / n;  // 칸이 그림 영역 안에 들어가게
  const x = scale(xs[0], xs[n - 1], M.l + cw / 2, width - M.r - 56 - cw / 2), y = scale(ys[0], ys[n - 1], h - M.b - ch / 2, M.t + ch / 2);
  const bx = c.best[c.x.name], by = c.best[c.y.name];
  const legendStops = useMemo(() => Array.from({ length: 6 }, (_, i) => lo + (i / 5) * (hi - lo)), [lo, hi]);
  return (
    <div className="chart" ref={ref}>
      <svg height={h} onMouseLeave={() => setHover(null)}>
        <Axes w={width - 56} h={h} x={x} y={y} xt={niceTicks(xs[0], xs[n - 1], 5)} yt={niceTicks(ys[0], ys[n - 1], 5)}
          xLabel={c.x.name + (c.x.unit ? ` (${c.x.unit})` : "")} yLabel={c.y.name + (c.y.unit ? ` (${c.y.unit})` : "")} />
        {z.map((row, j) => row.map((v, i) => (
          <rect key={`${i}-${j}`} x={x(xs[i]) - cw / 2} y={y(ys[j]) - ch / 2} width={cw + 0.5} height={ch + 0.5} fill={color(v)}
            onMouseEnter={() => setHover([i, j])} />
        )))}
        {bx != null && by != null && <g><circle cx={x(bx)} cy={y(by)} r={7} fill="none" stroke="var(--color-surface)" strokeWidth={4} />
          <circle cx={x(bx)} cy={y(by)} r={7} fill="none" stroke="var(--chart-mark)" strokeWidth={2} /></g>}
        {hover && <rect x={x(xs[hover[0]]) - cw / 2} y={y(ys[hover[1]]) - ch / 2} width={cw} height={ch} fill="none" stroke="var(--color-text)" strokeWidth={1.5} />}
        <g transform={`translate(${width - 44} ${M.t})`}>
          {legendStops.map((v, i) => <rect key={i} x={0} y={(5 - i) * ((h - M.b - M.t) / 6)} width={12} height={(h - M.b - M.t) / 6} fill={color(v)} />)}
          <text x={16} y={10} className="ink">{fmt(hi)}</text>
          <text x={16} y={h - M.b - M.t} className="ink">{fmt(lo)}</text>
        </g>
      </svg>
      {hover && <Tooltip x={x(xs[hover[0]])} y={y(ys[hover[1]])} width={width}>
        {c.x.name} {fmt(xs[hover[0]], 4)} · {c.y.name} {fmt(ys[hover[1]], 4)}<br /><strong>{mode === "mean" ? "예측" : "불확실성(±1σ)"} {fmt(z[hover[1]][hover[0]], 4)}</strong>
      </Tooltip>}
      <p className="small muted" style={{ margin: "4px 0 0" }}>{zLabel} · 진할수록 {mode === "mean" ? "예측값이 큼" : "불확실성이 큼"} · 테두리 원 = 모델 기준 최적 조건</p>
    </div>
  );
}

/** 변수 중요도: 가로 막대(ARD 길이척도의 역수, 합 = 1). */
export function ImportanceBars({ imp, low }: { imp: Record<string, number>; low?: string[] }) {
  const items = Object.entries(imp).sort((a, b) => b[1] - a[1]);
  const max = Math.max(...items.map((i) => i[1]), 1e-9);
  return (
    <div className="imp-bars">
      {items.map(([k, v]) => (
        <div key={k} className="imp-row" title={`${k}: ${(v * 100).toFixed(1)} %`}>
          <span className="imp-name">{k}</span>
          <span className="imp-track"><span className="imp-fill" style={{ width: `${(v / max) * 100}%` }} /></span>
          <span className="imp-val small">{(v * 100).toFixed(0)} %{low?.includes(k) ? " · 영향 작음" : ""}</span>
        </div>
      ))}
    </div>
  );
}
