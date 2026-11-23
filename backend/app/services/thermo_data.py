"""물질 및 반응 정보: 물성 조회, 상평형도, 반응 열역학.

API 키가 필요 없는 오픈소스 라이브러리를 사용한다.
- chemicals / thermo (Caleb Bell, MIT): 약 7만 종 물질의 식별자·임계상수·삼중점·생성엔탈피·표준엔트로피,
  증기압·승화압·열용량·몰부피 상관식
- CoolProp (MIT): 137종 순수 유체의 상태방정식. 지원 물질은 포화 곡선과 융해 곡선을 이 값으로 그린다.

라이브러리가 설치되지 않았으면 ThermoUnavailable 을 던지고, 나머지 앱 기능에는 영향을 주지 않는다.
값은 모두 SI 단위(K, Pa, J/mol, J/(mol·K))로 다루고 화면에서 변환한다."""
import json
import math
import re
import threading
from functools import lru_cache
from pathlib import Path

R = 8.314462618
T0 = 298.15
P0 = 1e5  # 표준 압력 1 bar
ALIAS_PATH = Path(__file__).resolve().parent.parent / "data" / "substance_aliases_ko.json"
PHASE_KO = {"solid": "고체", "liquid": "액체", "gas": "기체", "supercritical": "초임계 유체", "unknown": "판단 불가"}
PHASE_CODE = {"g": "gas", "l": "liquid", "s": "solid"}
PHASE_CODE_KO = {"g": "기체", "l": "액체", "s": "고체"}
_lock = threading.RLock()


class ThermoUnavailable(RuntimeError):
    pass


class NotFound(LookupError):
    def __init__(self, message: str, suggestions: list[dict] | None = None):
        super().__init__(message)
        self.suggestions = suggestions or []


def _libs():
    try:
        import chemicals  # noqa: F401
        import thermo  # noqa: F401
    except ImportError as e:  # pragma: no cover - 설치 환경에 따라 다름
        raise ThermoUnavailable("열역학 라이브러리(thermo, chemicals)가 설치되지 않았습니다. "
                                "backend 폴더에서 `pip install -r requirements.txt` 를 실행하세요.") from e


def _num(v):
    """NaN·무한대·None 을 None 으로."""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _safe(fn, *a, **k):
    try:
        return _num(fn(*a, **k))
    except Exception:  # noqa: BLE001 — 상관식 범위 밖·데이터 없음은 '값 없음'으로 처리
        return None


# ------------------------------------------------------------------ 물질 식별
@lru_cache
def aliases() -> dict[str, str]:
    return json.loads(ALIAS_PATH.read_text(encoding="utf-8"))["aliases"]


def suggest_names(q: str, limit: int = 8) -> list[dict]:
    q = q.strip()
    if not q:
        return []
    out = [{"ko": k, "query": v} for k, v in aliases().items() if q in k or k in q]
    return sorted(out, key=lambda x: (x["ko"] != q, len(x["ko"])))[:limit]


# 라디칼·원자: chemicals 에 열역학 데이터는 있지만 이름·화학식 검색이 틀리거나(예: "OH" → 수산화 이온,
# "CN" → 메틸아민) 식별자 데이터베이스에 없는 화학종. 화학식·영문·한국어 이름으로 정확히 찾게 한다.
RADICALS = {
    "H": ("12385-13-6", "atomic hydrogen", "수소 원자"), "O": ("17778-80-2", "atomic oxygen", "산소 원자"),
    "N": ("17778-88-0", "atomic nitrogen", "질소 원자"), "OH": ("3352-57-6", "hydroxyl radical", "하이드록실 라디칼"),
    "HO2": ("3170-83-0", "hydroperoxyl radical", "하이드로퍼옥실 라디칼"), "CH2": ("2465-56-7", "methylene", "메틸렌"),
    "CH3": ("2229-07-4", "methyl radical", "메틸 라디칼"), "HCO": ("2597-44-6", "formyl radical", "포밀 라디칼"),
    "C2H": ("2122-48-7", "ethynyl radical", "에티닐 라디칼"), "NH": ("13774-92-0", "imidogen", "이미도젠"),
    "NH2": ("13770-40-6", "amino radical", "아미노 라디칼"), "HNO": ("14332-28-6", "nitroxyl", "나이트록실"),
    "CN": ("2074-87-5", "cyano radical", "시아노 라디칼"), "NCO": ("22400-26-6", "isocyanate radical", "아이소시아네이트 라디칼"),
}
_RADICAL_KEYS = {k.lower(): f for f, (_, en, ko) in RADICALS.items() for k in (en, ko, ko.replace(" ", ""), RADICALS[f][0])}
_FORMULA_LIKE = re.compile(r"^(?:[A-Z][a-z]?\d*)+$")


def _radical(raw: str) -> dict | None:
    f = raw if raw in RADICALS else _RADICAL_KEYS.get(raw.lower()) or _RADICAL_KEYS.get(raw.replace(" ", "").lower())
    if not f:
        return None
    from chemicals.elements import molecular_weight

    cas, en, ko = RADICALS[f]
    atoms = atoms_of(f)
    return {"cas": cas, "name": en, "name_ko": ko, "iupac_name": "", "formula": f, "mw": _num(molecular_weight(atoms)),
            "smiles": "", "synonyms": [], "charge": 0, "radical": True}


@lru_cache(maxsize=512)
def _resolve(q: str) -> dict:
    _libs()
    from chemicals.identifiers import search_chemical

    raw = q.strip()
    if not raw:
        raise NotFound("물질명을 입력하세요.")
    rad = _radical(raw)
    if rad:
        return rad
    key = aliases().get(raw) or aliases().get(raw.replace(" ", "")) or raw
    with _lock:
        try:
            m = search_chemical(key)
        except Exception:  # noqa: BLE001
            m = None
    if m is None:
        raise NotFound(f"‘{raw}’에 해당하는 물질을 찾지 못했습니다. 영문 이름, CAS 번호 또는 화학식으로 입력해 보세요.",
                       suggest_names(raw))
    # 화학식으로 입력했는데 원자 조성이 다른 물질이 나오면(예: "CN" → 메틸아민 CH5N) 그 물질을 쓰지 않는다
    if key == raw and _FORMULA_LIKE.match(raw):
        try:
            same = atoms_of(raw) == atoms_of(m.formula)
        except Exception:  # noqa: BLE001
            same = False
        if not same:
            raise NotFound(f"화학식 ‘{raw}’에 해당하는 물질을 찾지 못했습니다(검색 결과가 다른 화학식 {m.formula}이라 쓰지 않았습니다). "
                           "물질 이름이나 CAS 번호로 입력해 보세요.", suggest_names(raw))
    hangul = lambda x: re.search(r"[가-힣]", x) is not None  # noqa: E731
    ko = raw if (raw in aliases() and hangul(raw)) else next((k for k, v in aliases().items() if hangul(k) and v in (m.CASs, m.common_name, key)), "")
    return {"cas": m.CASs, "name": m.common_name or m.iupac_name or key, "name_ko": ko, "iupac_name": m.iupac_name or "",
            "formula": m.formula, "mw": _num(m.MW), "smiles": m.smiles or "", "synonyms": list(m.synonyms or [])[:8],
            "charge": int(m.charge or 0)}


def resolve(q: str) -> dict:
    return dict(_resolve(q.strip()))


def atoms_of(formula: str) -> dict[str, int]:
    from chemicals.elements import simple_formula_parser

    return simple_formula_parser(formula)


# ------------------------------------------------------------------ 물성
def _coolprop_fluid(cas: str) -> str | None:
    return _coolprop_map().get(cas)


@lru_cache
def _coolprop_map() -> dict[str, str]:
    try:
        from CoolProp.CoolProp import get_fluid_param_string, get_global_param_string
    except ImportError:
        return {}
    out = {}
    for f in get_global_param_string("FluidsList").split(","):
        try:
            cas = get_fluid_param_string(f, "CAS").strip()
        except Exception:  # noqa: BLE001
            continue
        if cas and cas not in out:
            out[cas] = f
    return out


@lru_cache(maxsize=256)
def properties(cas: str) -> dict:
    _libs()
    from chemicals import acentric, critical, phase_change, reaction, triple

    with _lock:
        p = {
            "Tm": _safe(phase_change.Tm, cas), "Tb": _safe(phase_change.Tb, cas),
            "Tt": _safe(triple.Tt, cas), "Pt": _safe(triple.Pt, cas),
            "Tc": _safe(critical.Tc, cas), "Pc": _safe(critical.Pc, cas), "Vc": _safe(critical.Vc, cas),
            "omega": _safe(acentric.omega, cas),
            "Hfus": _safe(phase_change.Hfus, cas),
            "Hf": {"g": _safe(reaction.Hfg, cas), "l": _safe(reaction.Hfl, cas), "s": _safe(reaction.Hfs, cas)},
            "S0": {"g": _safe(reaction.S0g, cas), "l": _safe(reaction.S0l, cas), "s": _safe(reaction.S0s, cas)},
        }
        import thermo

        hv = thermo.EnthalpyVaporization(CASRN=cas, Tb=p["Tb"], Tc=p["Tc"], Pc=p["Pc"], omega=p["omega"])
        p["Hvap_Tb"] = _safe(hv.T_dependent_property, p["Tb"]) if (hv.method and p["Tb"]) else None
    fluid = _coolprop_fluid(cas)
    if fluid:  # CoolProp 지원 물질은 상태방정식의 삼중점·임계점을 쓴다(곡선과 일치시키기 위함)
        from CoolProp.CoolProp import PropsSI

        for k, prop in (("Tt", "Ttriple"), ("Pt", "ptriple"), ("Tc", "Tcrit"), ("Pc", "pcrit")):
            v = _safe(PropsSI, prop, fluid)
            if v:
                p[k] = v
    p["coolprop_fluid"] = fluid
    return p


def _pick_method(obj, need_lo: float | None, need_hi: float | None) -> bool:
    """thermo 의 기본 상관식은 적용 범위가 좁거나(예: 물 승화압 'Fit 2023' 은 155–161 K) 값이 비어 있을 수 있다.
    실제로 유한한 값을 돌려주는 상관식 중에서, 필요한 온도 구간과 가장 많이 겹치고 범위가 넓은 것을 고른다.
    같은 조건이면 라이브러리 기본값을 우선한다."""
    lims = {m: obj.T_limits[m] for m in (obj.all_methods or []) if m in obj.T_limits}
    if not lims:
        return bool(obj.method)
    default = obj.method
    lo_n = need_lo if need_lo is not None else min(a for a, _ in lims.values())
    hi_n = need_hi if need_hi is not None else max(b for _, b in lims.values())

    def works(m):
        a, b = lims[m]
        probes = [x for x in (max(a, lo_n), (max(a, lo_n) + min(b, hi_n)) / 2, min(b, hi_n)) if a <= x <= b] or [(a + b) / 2]
        try:
            obj.method = m
            return all((v := _num(obj.T_dependent_property(x))) is not None and v > 0 for x in probes)
        except Exception:  # noqa: BLE001
            return False

    valid = [m for m in lims if works(m)]
    if not valid:
        obj.method = default
        return bool(default)

    def score(m):
        a, b = lims[m]
        return (round(max(0.0, min(b, hi_n) - max(a, lo_n)), 6), m == default, b - a)

    obj.method = max(valid, key=score)
    return True


# ------------------------------------------------------------------ 상평형 곡선 함수
class _Curves:
    """한 물질의 포화(증발)·승화·융해 관계식. 범위를 벗어나면 None."""

    def __init__(self, cas: str):
        _libs()
        import thermo

        self.cas = cas
        self.p = properties(cas)
        self.fluid = self.p["coolprop_fluid"]
        Tt, Pt, Tc = self.p["Tt"], self.p["Pt"], self.p["Tc"]
        with _lock:
            self.vp = thermo.VaporPressure(CASRN=cas, Tb=self.p["Tb"], Tc=Tc, Pc=self.p["Pc"], omega=self.p["omega"])
            self.sp = thermo.SublimationPressure(CASRN=cas)
            if self.vp.method:
                _pick_method(self.vp, Tt, Tc)
            if self.sp.method:
                _pick_method(self.sp, Tt * 0.6 if Tt else None, Tt)
        self.vap_source = "CoolProp 상태방정식" if self.fluid else (f"thermo ({self.vp.method})" if self.vp.method else None)
        # 대응상태 원리 등 일반 추정식(물질별 실측 상관식이 아님)
        self.vap_estimated = (not self.fluid and str(self.vp.method).upper() in
                              {"BOILING_CRITICAL", "LEE_KESLER_PSAT", "AMBROSE_WALTON", "SANJARI", "EDALAT"})
        self.vap_range = None
        if self.fluid:
            self.vap_range = (Tt, Tc)
        elif self.vp.method:
            lo, hi = self.vp.T_limits[self.vp.method]
            lo = max(lo, Tt) if Tt else lo
            hi = min(hi, Tc) if Tc else hi
            if hi > lo:
                self.vap_range = (lo, hi)
        # 승화: 상관식이 있으면 사용, 없으면 삼중점에서 클라우지우스-클라페이론 추정
        self.sub_estimated = False
        self.sub_range = None
        if self.sp.method:
            lo, hi = self.sp.T_limits[self.sp.method]
            hi = min(hi, Tt) if Tt else hi
            # 상관식이 삼중점까지 이어지고, 삼중점 압력과 맞을 때만 사용한다
            reaches = not Tt or hi >= Tt - 0.5
            p_end = _safe(self.sp.T_dependent_property, hi) if hi > lo else None
            consistent = not (Tt and Pt) or (p_end and abs(math.log(p_end / Pt)) < math.log(1.25))
            if hi > lo and reaches and consistent:
                self.sub_range = (max(lo, hi * 0.55), hi)
                self.sub_source = f"thermo ({self.sp.method})"
        if self.sub_range is None and Tt and Pt and self.p["Hfus"]:
            hvap = self._hvap_at_tt()
            if hvap:
                self.Hsub = hvap + self.p["Hfus"]
                Tlow = 1.0 / (1.0 / Tt + R * math.log(1e4) / self.Hsub)  # 삼중점 압력의 1/10,000 까지
                self.sub_range = (max(Tlow, Tt * 0.5), Tt)
                self.sub_estimated = True
                self.sub_source = "클라우지우스-클라페이론 추정 (ΔHsub = ΔHfus + ΔHvap)"
        # 융해: CoolProp 융해선 → 없으면 클라페이론 직선 추정
        self.melt_mode = None
        self.melt_source = None
        if self.fluid:
            try:
                from CoolProp import AbstractState
                import CoolProp

                st = AbstractState("HEOS", self.fluid)
                if st.has_melting_line():
                    self._AS, self._CP = st, CoolProp
                    self.melt_pmin = max(st.melting_line(CoolProp.iP_min, -1, 0), Pt or 0)
                    self.melt_pmax = st.melting_line(CoolProp.iP_max, -1, 0)
                    self.melt_mode, self.melt_source = "coolprop", "CoolProp 융해선"
            except Exception:  # noqa: BLE001
                self.melt_mode = None
        if self.melt_mode is None and Tt and Pt and self.p["Hfus"]:
            slope = self._clapeyron_slope()
            if slope:
                self.melt_slope = slope
                self.melt_pmin, self.melt_pmax = Pt, max(1e8, 10 * (self.p["Pc"] or 0))
                self.melt_mode, self.melt_source = "clapeyron", "클라페이론 직선 추정 (고체 몰부피는 Goodman 추정식)"

    def _hvap_at_tt(self):
        Tt = self.p["Tt"]
        if not self.vap_range:
            return None
        a = max(self.vap_range[0], Tt)
        b = min(a * 1.03, self.vap_range[1])
        pa, pb = self.psat(a), self.psat(b)
        if not (pa and pb) or b <= a:
            return None
        return -R * (math.log(pb) - math.log(pa)) / (1 / b - 1 / a)

    def _clapeyron_slope(self):
        import thermo

        cas, Tt = self.cas, self.p["Tt"]
        try:
            with _lock:
                md = resolve(cas)
                vl = thermo.VolumeLiquid(CASRN=cas, MW=md["mw"], Tb=self.p["Tb"], Tc=self.p["Tc"], Pc=self.p["Pc"], Vc=self.p["Vc"],
                                         omega=self.p["omega"])
                vml = _num(vl.T_dependent_property(Tt)) if vl.method else None
                vs = thermo.VolumeSolid(CASRN=cas, MW=md["mw"], Tt=Tt, Vml_Tt=vml)
                vms = _num(vs.T_dependent_property(Tt)) if vs.method else None
        except Exception:  # noqa: BLE001
            return None
        if not (vml and vms) or abs(vml - vms) < 1e-9:
            return None
        return self.p["Hfus"] / (Tt * (vml - vms))  # Pa/K

    # --- 관계식
    def psat(self, T):
        if not self.vap_range or not (self.vap_range[0] - 1e-9 <= T <= self.vap_range[1] + 1e-9):
            return None
        if self.fluid:
            from CoolProp.CoolProp import PropsSI

            Tc = self.p["Tc"]
            if T >= Tc - 1e-6:
                return self.p["Pc"]
            return _safe(PropsSI, "P", "T", T, "Q", 0, self.fluid)
        with _lock:
            return _safe(self.vp.T_dependent_property, T)

    def psub(self, T):
        if not self.sub_range or not (self.sub_range[0] - 1e-9 <= T <= self.sub_range[1] + 1e-9):
            return None
        if self.sub_estimated:
            Tt, Pt = self.p["Tt"], self.p["Pt"]
            return Pt * math.exp(-self.Hsub / R * (1 / T - 1 / Tt))
        with _lock:
            return _safe(self.sp.T_dependent_property, T)

    def tmelt(self, P):
        """압력 P 에서의 융해 온도."""
        if not self.melt_mode or not (self.melt_pmin * (1 - 1e-9) <= P <= self.melt_pmax):
            return None
        if self.melt_mode == "coolprop":
            with _lock:
                return _safe(self._AS.melting_line, self._CP.iT, self._CP.iP, P)
        return self.p["Tt"] + (P - self.p["Pt"]) / self.melt_slope


@lru_cache(maxsize=128)
def _curves(cas: str) -> _Curves:
    return _Curves(cas)


def _geom(a, b, n):
    return [a * (b / a) ** (i / (n - 1)) for i in range(n)]


def _lin(a, b, n):
    return [a + (b - a) * i / (n - 1) for i in range(n)]


@lru_cache(maxsize=128)
def phase_diagram(cas: str) -> dict:
    """P-T 상평형도 데이터. 각 곡선은 [{T, P}] (K, Pa)."""
    c = _curves(cas)
    p = c.p
    series = []
    if c.vap_range:
        lo, hi = c.vap_range
        # 임계점 근처는 압력이 급하게 변하므로 촘촘하게
        Ts = sorted(set(_lin(lo, hi, 70) + [hi - (hi - lo) * f for f in (0.02, 0.01, 0.004, 0.001)]))
        pts = [{"T": T, "P": c.psat(T)} for T in Ts]
        series.append({"key": "vaporization", "label": "증발 곡선 (액체–기체)", "source": c.vap_source, "estimated": c.vap_estimated,
                       "points": [x for x in pts if x["P"] and x["P"] > 0]})
    if c.sub_range:
        lo, hi = c.sub_range
        pts = [{"T": T, "P": c.psub(T)} for T in _lin(lo, hi, 50)]
        series.append({"key": "sublimation", "label": "승화 곡선 (고체–기체)", "source": c.sub_source, "estimated": c.sub_estimated,
                       "points": [x for x in pts if x["P"] and x["P"] > 0]})
    if c.melt_mode:
        top = c.melt_pmax
        if c.melt_mode == "coolprop":
            top = min(top, max(1000 * (p["Pc"] or 1e6), 1e9))
        pts = [{"T": c.tmelt(P), "P": P} for P in _geom(max(c.melt_pmin, 1e-3), top, 70)]
        pts = [x for x in pts if x["T"] and x["T"] > 0]
        if len(pts) > 1:
            series.append({"key": "melting", "label": "융해 곡선 (고체–액체)", "source": c.melt_source,
                           "estimated": c.melt_mode == "clapeyron", "points": pts})
    series = [s for s in series if len(s["points"]) > 1]
    points = []
    if p["Tt"] and p["Pt"]:
        points.append({"key": "triple", "label": "삼중점", "T": p["Tt"], "P": p["Pt"]})
    if p["Tc"] and p["Pc"] and c.vap_range:
        points.append({"key": "critical", "label": "임계점", "T": p["Tc"], "P": p["Pc"]})
    notes = []
    if not any(s["key"] == "melting" for s in series):
        notes.append("융해 곡선 데이터가 없어 고체–액체 경계를 그리지 못했습니다.")
    if not any(s["key"] == "vaporization" for s in series):
        notes.append("증기압 데이터가 없어 액체–기체 경계를 그리지 못했습니다.")
    if any(s["estimated"] for s in series):
        notes.append("점선은 추정 곡선입니다. 실측·상태방정식 값과 다를 수 있습니다.")
    if c.fluid:
        notes.append(f"CoolProp 지원 물질({c.fluid})이라 포화 곡선과 삼중점·임계점은 상태방정식 값입니다.")
    return {"series": series, "points": points, "regions": _region_anchors(c, series), "notes": notes,
            "available": bool(series)}


def _region_anchors(c: _Curves, series) -> list[dict]:
    """상 영역 이름표를 놓을 위치(대략)."""
    p, out = c.p, []
    Tt, Pt, Tc, Pc = p["Tt"], p["Pt"], p["Tc"], p["Pc"]
    if c.vap_range:
        lo, hi = c.vap_range
        Tm = lo + 0.55 * (hi - lo)
        ps = c.psat(Tm)
        if ps:
            out.append({"phase": "gas", "label": "기체", "T": Tm, "P": ps / 40})
            out.append({"phase": "liquid", "label": "액체", "T": lo + 0.4 * (hi - lo), "P": (c.psat(lo + 0.4 * (hi - lo)) or ps) * 40})
    if Tt and Pt and c.sub_range:
        Ts = Tt - 0.12 * ((Tc or Tt * 1.5) - Tt)
        Ts = max(Ts, c.sub_range[0])
        pv = c.psub(Ts)
        if pv:
            out.append({"phase": "solid", "label": "고체", "T": Ts, "P": max(pv, Pt) * 40})
    if Tc and Pc and c.vap_range:
        out.append({"phase": "supercritical", "label": "초임계", "T": Tc * 1.06, "P": Pc * 15})
    return out


def phase_at(cas: str, T: float, P: float) -> dict:
    """(T, P)에서의 평형 상(단일 성분)."""
    c = _curves(cas)
    p = c.p
    Tt, Pt, Tc, Pc = p["Tt"], p["Pt"], p["Tc"], p["Pc"]
    note = ""

    def out(phase, note=""):
        return {"phase": phase, "label": PHASE_KO[phase], "note": note}

    if Tc and T >= Tc:
        return out("supercritical") if (Pc and P >= Pc) else out("gas", "임계온도 이상이므로 압축해도 액화되지 않습니다.")
    if Tt and c.vap_range and T >= Tt:
        ps = c.psat(T)
        if ps is None:
            return out("unknown", "이 온도에서 증기압 데이터가 없습니다.")
        if P < ps:
            return out("gas")
        tm = c.tmelt(P) if (P >= (Pt or 0)) else None
        if tm is not None and T < tm:
            return out("solid")
        if tm is None and not c.melt_mode:
            note = "융해 곡선 데이터가 없어 고압에서의 고체 여부는 판단하지 못했습니다."
        return out("liquid", note)
    if Tt and T < Tt:
        pv = c.psub(T)
        if pv is None:
            return out("unknown", "이 온도에서 승화압 데이터가 없습니다.")
        if P < pv:
            return out("gas")
        tm = c.tmelt(P) if (Pt and P >= Pt) else None
        if tm is not None and T > tm:
            return out("liquid")  # 물처럼 융해 곡선 기울기가 음수인 경우
        return out("solid")
    # 삼중점 데이터가 없으면 1기압 부근에서만 녹는점·끓는점으로 판단
    if 0.5e5 <= P <= 2e5 and (p["Tm"] or p["Tb"]):
        approx = "1기압 녹는점·끓는점으로 판단한 근사값입니다."
        if p["Tm"] and T < p["Tm"]:
            return out("solid", approx)
        if p["Tb"] and T < p["Tb"]:
            return out("liquid", approx)
        if p["Tb"]:
            return out("gas", approx)
    return out("unknown", "삼중점·증기압 데이터가 부족해 판단하지 못했습니다.")


def substance_info(q: str) -> dict:
    md = resolve(q)
    p = properties(md["cas"])
    out = {**md, "properties": {k: v for k, v in p.items() if k != "coolprop_fluid"}, "coolprop_fluid": p["coolprop_fluid"],
           "phase_diagram": phase_diagram(md["cas"])}
    if md.get("radical"):
        out["phase_diagram"] = {**out["phase_diagram"], "notes": ["라디칼·원자는 기체 열역학 데이터만 있어 상평형도를 그릴 수 없습니다."]}
    return out


# ------------------------------------------------------------------ 반응 열역학
class ReactionError(ValueError):
    def __init__(self, issues: list[dict], suggestion: list[float] | None = None):
        super().__init__("; ".join(i["message"] for i in issues))
        self.issues, self.suggestion = issues, suggestion


def _cp_obj(cas: str, phase: str, T: float = T0):
    import thermo

    cls = {"g": thermo.HeatCapacityGas, "l": thermo.HeatCapacityLiquid, "s": thermo.HeatCapacitySolid}[phase]
    try:
        with _lock:
            obj = cls(CASRN=cas)
            if obj.method:
                _pick_method(obj, min(T, T0), max(T, T0))
        return obj if obj.method else None
    except Exception:  # noqa: BLE001
        return None


def _cp_limits(sp: dict):
    obj = sp.get("_cp")
    return obj.T_limits[obj.method] if obj is not None else None


def _cp_piece(obj, a: float, b: float) -> tuple[float, float]:
    """a<b 구간의 (∫Cp dT, ∫Cp/T dT). 상관식 범위 안은 적분, 밖은 경계값 열용량을 상수로 둔다
    (라이브러리의 선형 외삽은 고온에서 비현실적으로 커질 수 있어 보수적으로 처리)."""
    lo, hi = obj.T_limits[obj.method]
    h = st = 0.0
    segs = []
    if a < lo:
        segs.append(("const", a, min(b, lo), lo))
    if b > lo and a < hi:
        segs.append(("fit", max(a, lo), min(b, hi), None))
    if b > hi:
        segs.append(("const", max(a, hi), b, hi))
    for kind, x, y, at in segs:
        if y <= x:
            continue
        if kind == "fit":
            dh = _num(obj.T_dependent_property_integral(x, y))
            ds = _num(obj.T_dependent_property_integral_over_T(x, y))
            if dh is None or ds is None:  # 적분식이 없는 상관식: 중간 온도의 열용량으로 근사
                cp = _num(obj.T_dependent_property((x + y) / 2)) or 0.0
                dh, ds = cp * (y - x), cp * math.log(y / x)
        else:
            cp = _num(obj.T_dependent_property(at)) or 0.0
            dh, ds = cp * (y - x), cp * math.log(y / x)
        h += dh
        st += ds
    return h, st


def _cp_terms(sp: dict, T: float) -> tuple[float, float]:
    """(∫Cp dT, ∫Cp/T dT) from 298.15 K to T."""
    if abs(T - T0) < 1e-9:
        return 0.0, 0.0
    if sp.get("cp_const") is not None:
        cp = sp["cp_const"]
        return cp * (T - T0), cp * math.log(T / T0)
    obj = sp.get("_cp")
    if obj is None:
        return 0.0, 0.0
    with _lock:
        if T >= T0:
            return _cp_piece(obj, T0, T)
        h, st = _cp_piece(obj, T, T0)
        return -h, -st


def _extrapolated(species, T: float) -> bool:
    for sp in species:
        lim = _cp_limits(sp) if sp.get("cp_const") is None else None
        if lim and not (lim[0] - 1e-6 <= T <= lim[1] + 1e-6 and lim[0] - 1e-6 <= T0 <= lim[1] + 1e-6):
            return True
    return False


def _element_balance(species) -> dict:
    bal: dict[str, float] = {}
    for sp in species:
        sign = 1 if sp["side"] == "product" else -1
        for el, n in sp["atoms"].items():
            bal[el] = bal.get(el, 0.0) + sign * sp["coef"] * n
    return {el: v for el, v in bal.items() if abs(v) > 1e-9}


def balance(entries: list[dict]) -> list[float]:
    """반응물·생성물 화학식으로 최소 정수 계수를 구한다."""
    _libs()
    return _balance_atoms([atoms_of(resolve(e["name"])["formula"]) for e in entries], [e["side"] for e in entries])


def _balance_atoms(atoms: list[dict], sides: list[str]) -> list[float]:
    _libs()
    from chemicals.reaction import balance_stoichiometry, stoichiometric_matrix

    try:
        coefs = balance_stoichiometry(stoichiometric_matrix(atoms, [s == "reactant" for s in sides]))
    except Exception as e:  # noqa: BLE001
        raise ReactionError([{"level": "error", "message": f"계수를 자동으로 맞출 수 없습니다 ({type(e).__name__}). 반응물과 생성물을 확인하세요."}]) from e
    coefs = [_num(c) for c in coefs]
    if not coefs or any(c is None or c <= 0 for c in coefs):
        raise ReactionError([{"level": "error", "message": "양의 계수로 균형을 맞출 수 없습니다. 반응물·생성물 구성을 확인하세요."}])
    return coefs


def _prepare(entries: list[dict], T: float, P: float, issues: list[dict]) -> list[dict]:
    species = []
    for i, e in enumerate(entries):
        label = e.get("name", "").strip() or f"{i + 1}번째 물질"
        try:
            md = resolve(e["name"])
        except NotFound as nf:
            issues.append({"level": "error", "message": str(nf), "index": i})
            continue
        ph = e.get("phase", "g")
        if md.get("charge"):
            issues.append({"level": "error", "index": i, "message":
                           f"‘{label}’은(는) 이온({md['formula']}, {md['name']})으로 인식되었습니다. 이온 반응은 지원하지 않습니다."})
            continue
        cas = md["cas"]
        props = properties(cas)
        atoms = atoms_of(md["formula"])
        sp = {**md, "index": i, "side": e["side"], "coef": float(e["coef"]), "phase": ph, "atoms": atoms,
              "pressure": float(e["pressure"]) if (ph == "g" and e.get("pressure")) else (P if ph == "g" else None),
              "notes": []}
        hf, s0 = props["Hf"][ph], props["S0"][ph]
        sp["Hf_source"] = sp["S0_source"] = "데이터베이스 (chemicals)"
        if md.get("radical"):
            sp["radical"] = True
            if ph != "g":
                issues.append({"level": "error", "index": i, "message": f"{label}: 라디칼·원자는 기체 데이터만 있습니다. 상을 기체로 바꾸세요."})
                continue
        if e.get("Hf") is not None:
            hf, sp["Hf_source"] = float(e["Hf"]) * 1000, "직접 입력"
        elif hf is None and len(atoms) == 1:
            hf, sp["Hf_source"] = 0.0, "기준 상태 원소 (0으로 둠)"
            sp["notes"].append("생성엔탈피 데이터가 없어 기준 상태 원소로 보고 0으로 두었습니다. 이 상이 그 원소의 기준 상태가 아니면 직접 입력하세요.")
        if e.get("S0") is not None:
            s0, sp["S0_source"] = float(e["S0"]), "직접 입력"
        n_atoms = sum(atoms.values())
        if s0 is not None and sp["S0_source"] != "직접 입력" and s0 < 2.5 * n_atoms and n_atoms > 1:
            issues.append({"level": "error", "index": i, "message":
                           f"{label}({PHASE_CODE_KO[ph]})의 표준엔트로피 데이터({s0:.3g} J/(mol·K))가 비정상적으로 작습니다. 문헌값을 직접 입력하세요."})
        if hf is None:
            issues.append({"level": "error", "index": i, "message":
                           f"{label}({PHASE_CODE_KO[ph]})의 표준생성엔탈피 데이터가 없습니다. 다른 상을 선택하거나 문헌값을 직접 입력하세요."})
        if s0 is None:
            issues.append({"level": "error", "index": i, "message":
                           f"{label}({PHASE_CODE_KO[ph]})의 표준엔트로피 데이터가 없습니다. 다른 상을 선택하거나 문헌값을 직접 입력하세요."})
        sp["Hf"], sp["S0"] = hf, s0
        if e.get("Cp") is not None:
            sp["cp_const"], sp["Cp_source"] = float(e["Cp"]), "직접 입력 (상수)"
            sp["Cp298"] = sp["cp_const"]
        else:
            obj = _cp_obj(cas, ph, T)
            sp["_cp"] = obj
            if obj is None:
                sp["Cp_source"], sp["Cp298"] = None, None
                if abs(T - T0) > 1e-6:
                    sp["notes"].append("열용량 데이터가 없어 이 물질의 온도 보정은 생략했습니다(ΔCp 기여 0).")
            else:
                sp["Cp_source"] = f"thermo ({obj.method})"
                with _lock:
                    sp["Cp298"] = _safe(obj.T_dependent_property, T0)
                lo, hi = obj.T_limits[obj.method]
                if not (lo <= T <= hi) or not (lo <= T0 <= hi):
                    sp["notes"].append(f"열용량 상관식 적용 범위({lo:.0f}–{hi:.0f} K) 밖은 경계값의 열용량을 상수로 두고 계산했습니다(외삽).")
        # 선택한 상이 반응 조건과 맞는지
        try:
            ph_now = phase_at(cas, T, sp["pressure"] or P)
        except Exception:  # noqa: BLE001
            ph_now = {"phase": "unknown"}
        expect = PHASE_CODE[ph]
        actual = ph_now["phase"]
        if actual not in ("unknown",) and not (expect == actual or (expect == "gas" and actual == "supercritical")):
            msg = (f"이 조건(T, P)에서 순수 {label}의 평형 상태는 {PHASE_KO[actual]}입니다. "
                   f"{PHASE_CODE_KO[ph]} 상태 값이 의도한 것인지 확인하세요.")
            if ph == "g" and not e.get("pressure"):
                msg += (" 분압을 비워 두어 전체 압력으로 판정했습니다. 혼합물에서는 각 기체의 분압이 더 낮으므로 "
                        "‘직접 입력’에 분압을 넣어 다시 확인하세요.")
            sp["notes"].append(msg)
        species.append(sp)
    return species


def _state(species, T):
    dH = dS = 0.0
    for sp in species:
        nu = sp["coef"] if sp["side"] == "product" else -sp["coef"]
        h, s = _cp_terms(sp, T)
        dH += nu * (sp["Hf"] + h)
        dS += nu * (sp["S0"] + s)
    return dH, dS


def calculate(entries: list[dict], T: float, P: float, t_range: tuple[float, float] | None = None,
              equilibrium: bool = False) -> dict:
    """반응 열역학. entries: [{name, coef, phase(g|l|s), side(reactant|product), pressure?(Pa), Hf?(kJ/mol), S0?, Cp?}]
    T(K), P(Pa). 기체는 이상기체, 응축상의 압력 효과는 무시한다.
    equilibrium=True 면 반응물을 계수만큼 넣었을 때의 평형 조성도 구한다."""
    _libs()
    issues: list[dict] = []
    if not any(e["side"] == "reactant" for e in entries) or not any(e["side"] == "product" for e in entries):
        raise ReactionError([{"level": "error", "message": "반응물과 생성물을 각각 하나 이상 입력하세요."}])
    if not (1.0 <= T <= 6000.0):
        raise ReactionError([{"level": "error", "message": "온도는 1–6000 K 범위로 입력하세요."}])
    if not (1.0 <= P <= 1e10):
        raise ReactionError([{"level": "error", "message": "압력은 1 Pa–10 GPa 범위로 입력하세요."}])
    if any(float(e["coef"]) <= 0 for e in entries):
        raise ReactionError([{"level": "error", "message": "계수는 0보다 커야 합니다."}])
    species = _prepare(entries, T, P, issues)
    if any(i["level"] == "error" for i in issues):
        raise ReactionError(issues)
    unbalanced = _element_balance(species)
    if unbalanced:
        detail = ", ".join(f"{el} {v:+g}" for el, v in sorted(unbalanced.items()))
        suggestion = None
        try:
            suggestion = _balance_atoms([sp["atoms"] for sp in species], [sp["side"] for sp in species])
        except ReactionError:
            pass
        raise ReactionError([{"level": "error", "message": f"원소 수지가 맞지 않습니다 (생성물 − 반응물: {detail}). 계수를 확인하세요."}],
                            suggestion)

    dH0, dS0 = _state(species, T0)
    dHT, dST_std = _state(species, T)
    dGT_std = dHT - T * dST_std
    p_term = sum((sp["coef"] if sp["side"] == "product" else -sp["coef"]) * math.log(sp["pressure"] / P0)
                 for sp in species if sp["phase"] == "g")
    dST = dST_std - R * p_term
    dGT = dGT_std + R * T * p_term
    log10K = -dGT_std / (R * T * math.log(10))
    dn_gas = sum((sp["coef"] if sp["side"] == "product" else -sp["coef"]) for sp in species if sp["phase"] == "g")

    lo, hi = t_range or (max(200.0, min(T, T0) * 0.6), min(max(T * 1.6, 1000.0), 3000.0))
    grid = sorted(set(_lin(lo, hi, 61) + [T, T0] if lo <= T0 <= hi else _lin(lo, hi, 61) + [T]))
    curve = []
    for t in grid:
        h, s = _state(species, t)
        g0 = h - t * s
        curve.append({"T": t, "dG0": g0, "dG": g0 + R * t * p_term, "dH": h, "extrapolated": _extrapolated(species, t)})
    crossings = []
    for a, b in zip(curve, curve[1:]):
        if a["dG0"] == 0 or (a["dG0"] < 0) != (b["dG0"] < 0):
            tx = a["T"] + (b["T"] - a["T"]) * (0 - a["dG0"]) / ((b["dG0"] - a["dG0"]) or 1)
            crossings.append({"T": tx, "extrapolated": a["extrapolated"] or b["extrapolated"]})

    for sp in species:
        for n in sp["notes"]:
            issues.append({"level": "warning", "index": sp["index"], "message": n})
    issues.append({"level": "info", "message": "기체는 이상기체로, 고체·액체의 압력 효과는 무시했습니다. 반응 속도(활성화 에너지)는 고려하지 않습니다."})
    eq = None
    if equilibrium:
        eq = equilibrium_composition(species, P, log10K * math.log(10))
        if eq and any(sp["phase"] == "g" and sp["pressure"] != P for sp in species):
            issues.append({"level": "info", "message": "평형 조성은 반응물을 계수만큼 넣고 전체 압력에서 구했습니다(입력한 분압은 쓰지 않음)."})

    def sp_out(sp):
        return {k: sp.get(k) for k in ("index", "name", "name_ko", "cas", "formula", "side", "coef", "phase", "pressure", "Hf", "S0",
                                       "Hf_source", "S0_source", "Cp298", "Cp_source", "radical")}

    return {
        "T": T, "P": P,
        "standard": {"T": T0, "dH": dH0, "dS": dS0, "dG": dH0 - T0 * dS0},
        "extrapolated": _extrapolated(species, T),
        "at_T": {"dH": dHT, "dS_std": dST_std, "dG_std": dGT_std, "log10K": log10K,
                 "K": 10 ** log10K if -300 < log10K < 300 else None},
        "at_TP": {"dH": dHT, "dS": dST, "dG": dGT},
        "dn_gas": dn_gas, "pressure_term": p_term,
        "spontaneous": dGT < 0,
        "equilibrium_T": crossings,
        "curve": curve,
        "species": [sp_out(sp) for sp in species],
        "issues": issues,
        "equation": _equation(species),
        "equilibrium": eq,
    }


def equilibrium_composition(species: list[dict], P: float, lnK: float) -> dict | None:
    """단일 반응의 평형 조성. 반응물을 계수만큼(mol) 넣고 반응 진행도 ξ 를 구한다.

    기체는 이상기체 혼합물(활동도 x·P/P°), 고체·액체는 순수 상(활동도 1)으로 본다.
    f(ξ) = Σν_g·ln(x_i·P/P°) − ln K 는 ξ 에 대해 단조 증가한다(코시-슈바르츠: Σν²/n·Σn ≥ (Σν)²)
    이므로 이분법으로 유일한 해를 찾는다. 해가 범위 밖이면 반응이 진행하지 않거나(ξ=0) 끝까지 진행한다(ξ=ξmax)."""
    if not any(sp["phase"] == "g" for sp in species):
        return None
    nu = [sp["coef"] if sp["side"] == "product" else -sp["coef"] for sp in species]
    n0 = [sp["coef"] if sp["side"] == "reactant" else 0.0 for sp in species]
    gas = [sp["phase"] == "g" for sp in species]
    xi_max = min(n0[i] / -nu[i] for i in range(len(species)) if nu[i] < 0)

    def amounts(xi):
        return [max(n0[i] + nu[i] * xi, 0.0) for i in range(len(species))]

    def f(xi):
        n = amounts(xi)
        ng = sum(v for v, g in zip(n, gas) if g)
        return sum(nu[i] * math.log(max(n[i], 1e-300) / ng * P / P0) for i in range(len(species)) if gas[i]) - lnK

    lo, hi = xi_max * 1e-12, xi_max * (1 - 1e-12)
    flo, fhi = f(lo), f(hi)
    if flo >= 0:
        xi, state = 0.0, "none"           # 정반응이 거의 일어나지 않는다
    elif fhi <= 0:
        xi, state = xi_max, "complete"     # 한계 반응물이 모두 소모될 때까지 진행
    else:
        a, b = lo, hi
        for _ in range(200):
            m = 0.5 * (a + b)
            if f(m) < 0:
                a = m
            else:
                b = m
        xi, state = 0.5 * (a + b), "equilibrium"
    n = amounts(xi)
    ng = sum(v for v, g in zip(n, gas) if g)
    rows = [{"index": sp["index"], "name": sp["name"], "name_ko": sp.get("name_ko", ""), "formula": sp["formula"], "phase": sp["phase"],
             "n0": n0[i], "n": n[i], "x": (n[i] / ng if (gas[i] and ng > 0) else None)} for i, sp in enumerate(species)]
    conv = {(sp.get("name_ko") or sp["name"]) + f"({sp['phase']})": (n0[i] - n[i]) / n0[i]
            for i, sp in enumerate(species) if n0[i] > 0}
    return {"extent": xi, "extent_max": xi_max, "state": state, "species": rows, "conversion": conv, "P": P}


def _equation(species) -> str:
    def side(s):
        return " + ".join(f"{'' if abs(sp['coef'] - 1) < 1e-12 else f'{sp['coef']:g} '}{sp['formula']}({sp['phase']})"
                          for sp in species if sp["side"] == s)
    return f"{side('reactant')} → {side('product')}"
