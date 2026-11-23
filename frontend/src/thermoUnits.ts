// 열역학 화면의 단위 변환과 숫자 표기. 서버는 SI(K, Pa, J)로 주고받는다.
export type TUnit = "C" | "K";
export type PUnit = "bar" | "atm" | "kPa" | "MPa" | "Pa";

export const T_UNITS: { v: TUnit; label: string }[] = [{ v: "C", label: "°C" }, { v: "K", label: "K" }];
export const P_UNITS: { v: PUnit; label: string; pa: number }[] = [
  { v: "bar", label: "bar", pa: 1e5 }, { v: "atm", label: "atm", pa: 101325 }, { v: "kPa", label: "kPa", pa: 1e3 },
  { v: "MPa", label: "MPa", pa: 1e6 }, { v: "Pa", label: "Pa", pa: 1 },
];

export const toK = (v: number, u: TUnit) => (u === "C" ? v + 273.15 : v);
export const fromK = (k: number, u: TUnit) => (u === "C" ? k - 273.15 : k);
export const tLabel = (u: TUnit) => (u === "C" ? "°C" : "K");
export const paOf = (u: PUnit) => P_UNITS.find((x) => x.v === u)!.pa;
export const toPa = (v: number, u: PUnit) => v * paOf(u);
export const fromPa = (pa: number, u: PUnit) => pa / paOf(u);

/** 유효숫자 기준 표기. 아주 크거나 작은 값은 지수 표기. */
export function fmt(v: number | null | undefined, sig = 4): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return "—";
  if (v === 0) return "0";
  const a = Math.abs(v);
  if (a >= 1e6 || a < 1e-3) {
    const [m, e] = v.toExponential(Math.max(sig - 1, 0)).split("e");
    return `${Number(m)}×10${sup(Number(e))}`;
  }
  const d = Math.max(0, sig - 1 - Math.floor(Math.log10(a)));
  return Number(v.toFixed(Math.min(d, 8))).toLocaleString("ko-KR", { maximumFractionDigits: Math.min(d, 8) });
}

const SUP: Record<string, string> = { "-": "⁻", "0": "⁰", "1": "¹", "2": "²", "3": "³", "4": "⁴", "5": "⁵", "6": "⁶", "7": "⁷", "8": "⁸", "9": "⁹" };
export const sup = (n: number) => String(n).split("").map((c) => SUP[c] ?? c).join("");

export const fmtT = (k: number | null | undefined, u: TUnit, sig = 5) =>
  k === null || k === undefined ? "—" : `${fmt(fromK(k, u), sig)} ${tLabel(u)}`;
export const fmtP = (pa: number | null | undefined, u: PUnit, sig = 4) =>
  pa === null || pa === undefined ? "—" : `${fmt(fromPa(pa, u), sig)} ${u}`;
