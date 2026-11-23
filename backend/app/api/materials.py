"""물질 및 반응 정보 API (물성·상평형도·반응 열역학)."""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, model_validator

from ..services import gri_mech as gm, thermo_data as td

router = APIRouter()


def _call(fn, *a, **k):
    try:
        return fn(*a, **k)
    except td.ThermoUnavailable as e:
        raise HTTPException(503, str(e))
    except td.NotFound as e:
        raise HTTPException(404, {"message": str(e), "suggestions": e.suggestions})
    except td.ReactionError as e:
        raise HTTPException(422, {"message": str(e), "issues": e.issues, "suggestion": e.suggestion})
    except gm.CanteraUnavailable as e:
        raise HTTPException(503, str(e))


@router.get("/materials/status")
def status():
    cantera = gm.available()
    try:
        td._libs()
    except td.ThermoUnavailable as e:
        return {"available": False, "coolprop": False, "message": str(e), "cantera": cantera}
    return {"available": True, "coolprop": bool(td._coolprop_map()), "coolprop_fluids": len(td._coolprop_map()), "cantera": cantera}


@router.get("/materials/gri-species")
def gri_species():
    return _call(gm.species_list)


@router.get("/materials/suggest")
def suggest(q: str = ""):
    return td.suggest_names(q)


@router.get("/materials/substance")
def substance(q: str):
    if not q.strip():
        raise HTTPException(422, "물질명을 입력하세요.")
    return _call(td.substance_info, q[:200])


@router.get("/materials/phase")
def phase(cas: str, T: float, P: float):
    if not (0 < T <= 10000) or not (0 < P <= 1e11):
        raise HTTPException(422, "온도와 압력은 0보다 커야 합니다.")
    return _call(td.phase_at, cas, T, P)


class SpeciesIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    coef: float = Field(1.0, gt=0, le=1000)
    phase: str = Field("g", pattern="^(g|l|s)$")
    side: str = Field(pattern="^(reactant|product)$")
    pressure: float | None = Field(None, gt=0, le=1e10)   # Pa, 기체 분압(비우면 전체 압력)
    Hf: float | None = Field(None, ge=-1e5, le=1e5)        # kJ/mol, 직접 입력
    S0: float | None = Field(None, ge=0, le=1e4)           # J/(mol·K), 직접 입력
    Cp: float | None = Field(None, gt=0, le=1e4)           # J/(mol·K), 직접 입력(상수)


class ReactionIn(BaseModel):
    species: list[SpeciesIn] = Field(min_length=2, max_length=12)
    T: float = Field(298.15, ge=1, le=6000)       # K
    P: float = Field(1e5, ge=1, le=1e10)          # Pa
    T_min: float | None = Field(None, ge=1, le=6000)
    T_max: float | None = Field(None, ge=1, le=6000)
    source: str = Field("thermo", pattern="^(thermo|gri30)$")
    equilibrium: str | None = Field(None, pattern="^(reaction|all)$")

    @model_validator(mode="after")
    def _range(self):
        if self.T_min is not None and self.T_max is not None and self.T_max <= self.T_min + 1:
            raise ValueError("그래프 온도 범위의 최댓값이 최솟값보다 커야 합니다.")
        return self


@router.post("/reactions/calculate")
def calculate(body: ReactionIn):
    rng = (body.T_min, body.T_max) if (body.T_min is not None and body.T_max is not None) else None
    return _call(td.calculate, [s.model_dump() for s in body.species], body.T, body.P, rng, body.source, body.equilibrium)


class BalanceIn(BaseModel):
    species: list[SpeciesIn] = Field(min_length=2, max_length=12)
    source: str = Field("thermo", pattern="^(thermo|gri30)$")


@router.post("/reactions/balance")
def balance(body: BalanceIn):
    return {"coefficients": _call(td.balance, [{"name": s.name, "side": s.side} for s in body.species], body.source)}
