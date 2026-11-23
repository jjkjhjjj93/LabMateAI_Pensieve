"""Cantera + GRI-Mech 3.0 (gri30.yaml) 기체 열역학.

GRI-Mech 3.0 은 천연가스 연소 메커니즘으로, 53종의 기체 화학종(C·H·O·N·Ar)만 포함한다.
각 화학종의 열역학은 NASA 7계수 다항식(표준 압력 1 atm)이다. 이 앱의 표준 상태는 1 bar 이므로
엔트로피를 S°(1 bar) = S°(1 atm) + R·ln(101325/100000) 로 변환해 쓴다.

GRI-Mech 에 없는 물질은 다른 데이터로 대신하지 않고 NotInMechanism 을 던진다."""
import math
import threading
from functools import lru_cache

R = 8.314462618
P_BAR = 1e5
MECH = "gri30.yaml"
MECH_LABEL = "GRI-Mech 3.0"
_lock = threading.RLock()

# 안정한 분자: CAS → GRI 화학종 이름 (이성질체가 있어 조성으로 짝짓지 않는다)
CAS_TO_GRI = {
    "1333-74-0": "H2", "7782-44-7": "O2", "7732-18-5": "H2O", "7722-84-1": "H2O2", "74-82-8": "CH4", "630-08-0": "CO",
    "124-38-9": "CO2", "50-00-0": "CH2O", "67-56-1": "CH3OH", "74-86-2": "C2H2", "74-85-1": "C2H4", "74-84-0": "C2H6",
    "463-51-4": "CH2CO", "7664-41-7": "NH3", "10102-43-9": "NO", "10102-44-0": "NO2", "10024-97-2": "N2O", "74-90-8": "HCN",
    "75-13-8": "HNCO", "420-05-3": "HOCN", "506-85-4": "HCNO", "7727-37-9": "N2", "7440-37-1": "AR", "74-98-6": "C3H8",
    "75-07-0": "CH3CHO",
}
GRI_TO_CAS = {v: k for k, v in CAS_TO_GRI.items()}
KO = {
    "H2": "수소", "H": "수소 원자", "O": "산소 원자", "O2": "산소", "OH": "하이드록실 라디칼", "H2O": "물(수증기)",
    "HO2": "하이드로퍼옥실 라디칼", "H2O2": "과산화수소", "C": "탄소 원자 (기체, 흑연 아님)", "CH": "메틸리딘 라디칼",
    "CH2": "메틸렌 (삼중항)", "CH2(S)": "메틸렌 (단일항)", "CH3": "메틸 라디칼", "CH4": "메탄", "CO": "일산화탄소",
    "CO2": "이산화탄소", "HCO": "포밀 라디칼", "CH2O": "포름알데하이드", "CH2OH": "하이드록시메틸 라디칼",
    "CH3O": "메톡시 라디칼", "CH3OH": "메탄올", "C2H": "에티닐 라디칼", "C2H2": "아세틸렌", "C2H3": "비닐 라디칼",
    "C2H4": "에틸렌", "C2H5": "에틸 라디칼", "C2H6": "에탄", "HCCO": "케테닐 라디칼", "CH2CO": "케텐", "HCCOH": "에티놀",
    "N": "질소 원자", "NH": "이미도젠 라디칼", "NH2": "아미노 라디칼", "NH3": "암모니아", "NNH": "다이아제닐 라디칼",
    "NO": "일산화질소", "NO2": "이산화질소", "N2O": "아산화질소", "HNO": "나이트록실", "CN": "시아노 라디칼",
    "HCN": "시안화수소", "H2CN": "H2CN 라디칼", "HCNN": "HCNN 라디칼", "HCNO": "풀민산", "HOCN": "시안산",
    "HNCO": "아이소시안산", "NCO": "아이소시아네이트 라디칼", "N2": "질소", "AR": "아르곤", "C3H7": "프로필 라디칼",
    "C3H8": "프로판", "CH2CHO": "포밀메틸 라디칼", "CH3CHO": "아세트알데하이드",
}
STABLE = set(CAS_TO_GRI.values())


class CanteraUnavailable(RuntimeError):
    pass


class NotInMechanism(LookupError):
    pass


def _ct():
    try:
        import cantera as ct
    except ImportError as e:  # pragma: no cover - 설치 환경에 따라 다름
        raise CanteraUnavailable("Cantera가 설치되지 않았습니다. backend 폴더에서 `pip install -r requirements.txt` 를 실행하세요.") from e
    return ct


def available() -> dict:
    try:
        ct = _ct()
    except CanteraUnavailable as e:
        return {"available": False, "message": str(e)}
    return {"available": True, "version": ct.__version__, "mechanism": MECH_LABEL, "species_count": len(species_names())}


@lru_cache
def _gas():
    with _lock:
        return _ct().Solution(MECH)


@lru_cache
def species_names() -> list[str]:
    return list(_gas().species_names)


def species_list() -> list[dict]:
    g = _gas()
    out = []
    for n in g.species_names:
        th = g.species(n).thermo
        out.append({"name": n, "ko": KO.get(n, ""), "stable": n in STABLE, "cas": GRI_TO_CAS.get(n),
                    "T_min": th.min_temp, "T_max": th.max_temp})
    return out


def exact_name(q: str) -> str | None:
    """입력이 GRI 화학종 이름과 정확히 같으면(대소문자 무시) 그 이름."""
    key = q.strip().upper()
    return next((n for n in species_names() if n.upper() == key), None)


def find(q: str, cas: str | None) -> str:
    """사용자 입력 → GRI 화학종 이름. 없으면 NotInMechanism."""
    n = exact_name(q)
    if n:
        return n
    if cas and cas in CAS_TO_GRI:
        return CAS_TO_GRI[cas]
    raise NotInMechanism(f"‘{q.strip()}’은(는) {MECH_LABEL}에 없는 물질입니다. {MECH_LABEL}에는 C·H·O·N 연소 화학종 "
                         f"{len(species_names())}종(기체)만 들어 있습니다. 데이터 출처를 thermo·chemicals로 바꾸거나 목록에 있는 물질을 쓰세요.")


def composition(name: str) -> dict[str, int]:
    return {el: int(round(v)) for el, v in _gas().species(name).composition.items() if v}


T_TOL = 5.0  # NASA 다항식 하한(300 K 등)보다 조금 낮은 298.15 K 평가는 관례상 허용


def thermo(name: str, T: float) -> dict:
    """J/mol 단위의 H°(T)(생성엔탈피 기준), S°(T, 1 bar), Cp°(T)."""
    th = _gas().species(name).thermo
    with _lock:
        h, s, cp = th.h(T) / 1000.0, th.s(T) / 1000.0, th.cp(T) / 1000.0
    s += R * math.log(th.reference_pressure / P_BAR)
    if abs(h) < 1e-3:  # 기준 원소(H2, O2, N2 …)의 수치 잡음
        h = 0.0
    return {"H": h, "S": s, "Cp": cp, "in_range": th.min_temp - T_TOL <= T <= th.max_temp, "T_min": th.min_temp, "T_max": th.max_temp}


def table(name: str, temps=(298.15, 500.0, 1000.0, 1500.0, 2000.0)) -> dict:
    th = _gas().species(name).thermo
    rows = [{"T": T, **{k: v for k, v in thermo(name, T).items() if k in ("H", "S", "Cp")}} for T in temps if T <= th.max_temp]
    return {"name": name, "ko": KO.get(name, ""), "composition": composition(name), "T_min": th.min_temp, "T_max": th.max_temp,
            "reference": f"{MECH_LABEL} (Cantera {_ct().__version__}), NASA 7계수 다항식", "rows": rows}


def equilibrium(species: list[dict], T: float, P: float, scope: str = "reaction") -> dict:
    """반응물을 계수만큼(mol) 넣고 T, P 에서 평형 조성을 구한다.
    scope='reaction': 반응식에 나온 화학종만 / 'all': GRI-Mech 53종 전부(부반응 생성물 포함)."""
    ct = _ct()
    names = list(dict.fromkeys(sp["_gri"] for sp in species))
    init = {}
    for sp in species:
        if sp["side"] == "reactant":
            init[sp["_gri"]] = init.get(sp["_gri"], 0.0) + sp["coef"]
    n_total = sum(init.values())
    with _lock:
        g = _gas()
        # 공유 객체(_gas)의 상태를 바꾸지 않도록 항상 새 Solution 을 만든다
        sol = ct.Solution(MECH) if scope == "all" else ct.Solution(thermo="ideal-gas", species=[g.species(n) for n in names])
        sol.TPX = T, P, init
        q = ct.Quantity(sol, moles=n_total)
        q.equilibrate("TP")
        moles = q.moles * q.X
        names_all = list(sol.species_names)
    rows = [{"name": n, "ko": KO.get(n, ""), "n0": init.get(n, 0.0), "n": float(m), "x": float(m / moles.sum())}
            for n, m in zip(names_all, moles)]
    # 반응식에 나온 화학종은 항상, 그 밖의 화학종은 몰분율 1 ppm 이상만 보여준다
    shown = [r for r in rows if r["name"] in names or r["x"] >= 1e-6]
    shown.sort(key=lambda r: (r["name"] not in names, -r["x"]))
    conv = {r["name"]: (r["n0"] - r["n"]) / r["n0"] for r in rows if r["n0"] > 0}
    return {"scope": scope, "T": T, "P": P, "species": shown, "conversion": conv, "n_total_initial": n_total,
            "n_total": float(moles.sum())}
