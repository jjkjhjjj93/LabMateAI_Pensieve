"""Cantera + GRI-Mech 3.0 데이터 출처."""
import math

import pytest
from fastapi.testclient import TestClient

pytest.importorskip("cantera")

from app.services import gri_mech as gm, thermo_data as td  # noqa: E402

API = "/api/v1"
S = lambda n, c, side, ph="g", **k: {"name": n, "coef": c, "phase": ph, "side": side, **k}  # noqa: E731
METHANOL = [S("이산화탄소", 1, "reactant"), S("수소", 3, "reactant"), S("메탄올", 1, "product"), S("물", 1, "product")]


def test_mechanism_has_53_gas_species_and_cas_map_matches_formulas():
    assert gm.available()["available"] and len(gm.species_names()) == 53
    for cas, name in gm.CAS_TO_GRI.items():
        assert td.atoms_of(td.resolve(cas)["formula"]) == gm.composition(name), (cas, name)
    assert set(gm.KO) == set(gm.species_names())  # 모든 화학종에 한국어 설명


@pytest.mark.parametrize("q,cas,name", [("물", "7732-18-5", "H2O"), ("CO2", "124-38-9", "CO2"), ("메탄올", "67-56-1", "CH3OH"),
                                        ("oh", None, "OH"), ("ch2(s)", None, "CH2(S)"), ("아르곤", "7440-37-1", "AR")])
def test_find(q, cas, name):
    assert gm.find(q, cas) == name


@pytest.mark.parametrize("q,cas", [("톨루엔", "108-88-3"), ("흑연", "7440-44-0"), ("탄산칼슘", "471-34-1")])
def test_not_in_mechanism(q, cas):
    with pytest.raises(gm.NotInMechanism, match="GRI-Mech 3.0에 없는 물질"):
        gm.find(q, cas)


def test_standard_state_converted_to_1_bar():
    t = gm.thermo("CO2", 298.15)
    raw = gm._gas().species("CO2").thermo.s(298.15) / 1000
    assert t["S"] - raw == pytest.approx(gm.R * math.log(101325 / 1e5))
    assert t["S"] == pytest.approx(213.8, abs=0.3) and t["H"] / 1e3 == pytest.approx(-393.5, abs=0.1)


def test_reaction_with_gri_matches_literature_and_thermo_source():
    g = td.calculate(METHANOL, 298.15, 1e5, source="gri30")
    assert g["source"] == "gri30" and g["species"][2]["Hf_source"].startswith("GRI-Mech 3.0")
    assert g["standard"]["dH"] / 1e3 == pytest.approx(-49.5, abs=1.5)
    assert g["standard"]["dG"] / 1e3 == pytest.approx(3.5, abs=1.5)
    for T in (298.15, 523.15, 800):
        a = td.calculate(METHANOL, T, 1e5, source="gri30")["at_T"]
        b = td.calculate(METHANOL, T, 1e5, source="thermo")["at_T"]
        assert a["dH"] == pytest.approx(b["dH"], abs=1500) and a["dG_std"] == pytest.approx(b["dG_std"], abs=2000)


def test_gri_rejects_missing_species_and_condensed_phases_without_fallback():
    with pytest.raises(td.ReactionError) as e:
        td.calculate([S("톨루엔", 1, "reactant"), S("수소", 3, "reactant"), S("메틸사이클로헥산", 1, "product")], 500, 1e5, source="gri30")
    assert sum("GRI-Mech 3.0에 없는 물질" in i["message"] for i in e.value.issues) == 2  # 톨루엔, 메틸사이클로헥산
    with pytest.raises(td.ReactionError) as e:
        td.calculate([S("메탄", 1, "reactant"), S("산소", 2, "reactant"), S("이산화탄소", 1, "product"), S("물", 2, "product", ph="l")],
                     298.15, 1e5, source="gri30")
    assert any("기체 상태 데이터만" in i["message"] for i in e.value.issues)
    # 같은 반응을 thermo 출처로는 계산할 수 있다
    td.calculate([S("메탄", 1, "reactant"), S("산소", 2, "reactant"), S("이산화탄소", 1, "product"), S("물", 2, "product", ph="l")], 298.15, 1e5)


def test_equilibrium_is_consistent_with_gibbs_energy():
    """Cantera 평형 조성으로 계산한 K_p 와, 앱이 ΔG°(T) 로 계산한 K 가 같아야 한다(독립 검증)."""
    T, P = 523.15, 5e6
    r = td.calculate(METHANOL, T, P, source="gri30", equilibrium="reaction")
    x = {s["name"]: s["x"] for s in r["equilibrium"]["species"]}
    kp = (x["CH3OH"] * x["H2O"]) / (x["CO2"] * x["H2"] ** 3) * (P / 1e5) ** -2
    assert math.log10(kp) == pytest.approx(r["at_T"]["log10K"], abs=0.01)
    assert 0.15 < r["equilibrium"]["conversion"]["CO2"] < 0.30  # 문헌상 평형 전환율 약 20–25 %


def test_equilibrium_all_species_shows_side_products_and_reaction_species():
    r = td.calculate(METHANOL, 523.15, 5e6, source="gri30", equilibrium="all")
    names = [s["name"] for s in r["equilibrium"]["species"]]
    assert {"CO2", "H2", "CH3OH", "H2O"} <= set(names) and "CH4" in names  # 메탄화가 열역학적으로 우세
    ch4 = next(s for s in r["equilibrium"]["species"] if s["name"] == "CH4")
    assert ch4["x"] > 0.1


def test_haber_equilibrium_ammonia_fraction():
    r = td.calculate([S("질소", 1, "reactant"), S("수소", 3, "reactant"), S("암모니아", 2, "product")], 723.15, 2e7,
                     source="gri30", equilibrium="reaction")
    nh3 = next(s for s in r["equilibrium"]["species"] if s["name"] == "NH3")
    # 이상기체 평형은 약 0.25. 실측 평형(약 0.35)은 고압 비이상성(퓨가시티) 때문에 더 높으며, 이 앱은 그 효과를 다루지 않는다.
    assert 0.22 < nh3["x"] < 0.30


def test_radical_and_extrapolation_notes():
    r = td.calculate([S("H2", 1, "reactant"), S("O2", 1, "reactant"), S("OH", 2, "product")], 4500, 1e5, source="gri30")
    msgs = " ".join(i["message"] for i in r["issues"])
    assert "라디칼·원자 화학종" in msgs and "외삽" in msgs and r["extrapolated"]


def test_substance_info_gri_block():
    w = td.substance_info("물")["gri"]
    assert w["included"] and w["name"] == "H2O" and w["rows"][0]["S"] == pytest.approx(188.8, abs=0.3)
    assert td.substance_info("톨루엔")["gri"] == {"available": True, "included": False,
                                                  "message": "GRI-Mech 3.0에 없는 물질입니다. (GRI-Mech 3.0에는 C·H·O·N 연소 화학종 53종의 기체만 들어 있습니다.)"}
    oh = td.substance_info("CH2(S)")
    assert oh["gri"]["included"] and oh["phase_diagram"]["available"] is False


@pytest.fixture()
def client(db):
    from app.main import app

    with TestClient(app) as c:
        yield c


def test_api(client):
    st = client.get(f"{API}/materials/status").json()["cantera"]
    assert st["available"] and st["version"].startswith("3.2") and st["species_count"] == 53
    assert len(client.get(f"{API}/materials/gri-species").json()) == 53
    body = {"species": METHANOL, "T": 523.15, "P": 5e6, "source": "gri30", "equilibrium": "reaction"}
    out = client.post(f"{API}/reactions/calculate", json=body).json()
    assert out["source_label"] == "Cantera GRI-Mech 3.0" and out["equilibrium"]["conversion"]["CO2"] > 0.1
    bad = {**body, "species": [S("톨루엔", 1, "reactant"), S("수소", 3, "reactant"), S("메탄", 7, "product")]}
    r = client.post(f"{API}/reactions/calculate", json=bad)
    assert r.status_code == 422 and "GRI-Mech 3.0에 없는 물질" in r.json()["detail"]["issues"][0]["message"]
    assert client.post(f"{API}/reactions/calculate", json={**body, "source": "nasa"}).status_code == 422
    unbalanced = {"species": [S("CH4", 1, "reactant"), S("O2", 1, "reactant"), S("CO2", 1, "product"), S("H2O", 1, "product")], "source": "gri30"}
    assert client.post(f"{API}/reactions/balance", json=unbalanced).json()["coefficients"] == [1, 2, 1, 2]


def test_api_without_cantera_keeps_thermo_source(client, monkeypatch):
    def boom():
        raise gm.CanteraUnavailable("Cantera가 설치되지 않았습니다.")
    monkeypatch.setattr(gm, "_ct", boom)
    body = {"species": METHANOL, "T": 523.15, "P": 5e6}
    r = client.post(f"{API}/reactions/calculate", json={**body, "source": "gri30"})
    assert r.status_code == 503 and "Cantera" in r.json()["detail"]
    assert client.post(f"{API}/reactions/calculate", json=body).status_code == 200  # thermo 출처는 그대로 동작
    assert client.get(f"{API}/materials/status").json()["cantera"]["available"] is False


def test_radical_query_is_not_mixed_with_ion_and_ions_are_rejected():
    oh = td.substance_info("OH")
    assert oh["name"] == "OH" and oh["properties"] is None and oh["gri"]["ko"] == "하이드록실 라디칼"  # 수산화 이온과 섞지 않는다
    assert td.substance_info("H2O")["properties"] is not None  # 안정한 분자는 chemicals 데이터도 함께
    with pytest.raises(td.ReactionError) as e:
        td.calculate([S("H2", 1, "reactant"), S("O2", 1, "reactant"), S("OH", 2, "product")], 3000, 1e5)  # thermo 출처
    assert any("이온" in i["message"] and "GRI-Mech" in i["message"] for i in e.value.issues)


def test_reference_elements_have_near_zero_enthalpy():
    # 부동소수점 잡음은 0으로 정리하되, 다항식 자체의 미세한 값(N2 약 1.4 J/mol)은 그대로 둔다
    assert gm.thermo("H2", 298.15)["H"] == 0.0
    for n in ("O2", "N2"):
        assert abs(gm.thermo(n, 298.15)["H"]) < 2.0
