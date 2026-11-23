"""물질 및 반응 정보: 상평형도, 상 판정, 반응 열역학(문헌값 비교), API."""
import json

import pytest
from fastapi.testclient import TestClient

pytest.importorskip("thermo")
pytest.importorskip("chemicals")

from app.services import thermo_data as td  # noqa: E402

API = "/api/v1"
S = lambda n, c, ph, side, **k: {"name": n, "coef": c, "phase": ph, "side": side, **k}  # noqa: E731


def test_korean_aliases_all_resolve():
    bad = []
    for ko in td.aliases():
        try:
            td.resolve(ko)
        except td.NotFound:
            bad.append(ko)
    assert not bad


@pytest.mark.parametrize("q,cas", [("물", "7732-18-5"), ("H2O", "7732-18-5"), ("7732-18-5", "7732-18-5"), ("carbon dioxide", "124-38-9"),
                                   ("메탄올", "67-56-1"), ("CH3OH", "67-56-1"), ("알루미나", "1344-28-1")])
def test_resolve(q, cas):
    assert td.resolve(q)["cas"] == cas


def test_resolve_unknown_gives_suggestions():
    with pytest.raises(td.NotFound) as e:
        td.resolve("메탄올렌")
    assert any(s["ko"] == "메탄올" for s in e.value.suggestions)


def test_water_phase_diagram():
    d = td.substance_info("물")
    p = d["properties"]
    assert p["Tt"] == pytest.approx(273.16, abs=0.01) and p["Pt"] == pytest.approx(611.65, rel=1e-3)
    assert p["Tc"] == pytest.approx(647.096, abs=0.01) and p["Pc"] == pytest.approx(22.064e6, rel=1e-3)
    series = {s["key"]: s for s in d["phase_diagram"]["series"]}
    assert set(series) == {"vaporization", "sublimation", "melting"} and not any(s["estimated"] for s in series.values())
    vap = series["vaporization"]["points"]
    # 100 °C 부근 증기압 ≈ 1 atm
    near = min(vap, key=lambda x: abs(x["T"] - 373.124))
    assert abs(near["T"] - 373.124) < 6
    sub = series["sublimation"]["points"]
    assert sub[-1]["P"] == pytest.approx(611.65, rel=0.01)  # 승화 곡선이 삼중점에서 이어진다
    melt = series["melting"]["points"]
    low = [x for x in melt if x["P"] < 2e8]
    assert low[-1]["T"] < low[0]["T"]  # 얼음 Ih: 압력이 오르면 녹는점이 내려간다
    assert {x["key"] for x in d["phase_diagram"]["points"]} == {"triple", "critical"}
    json.dumps(d)  # NaN·무한대 없이 직렬화 가능


@pytest.mark.parametrize("T,P,phase", [(298.15, 1e5, "liquid"), (393.15, 1e5, "gas"), (263.15, 1e5, "solid"),
                                       (263.15, 2e8, "liquid"), (700, 3e7, "supercritical"), (700, 1e6, "gas"),
                                       (298.15, 1000, "gas"), (253.15, 1000, "solid")])
def test_water_phase_at(T, P, phase):
    assert td.phase_at("7732-18-5", T, P)["phase"] == phase


@pytest.mark.parametrize("T,P,phase", [(298.15, 1e5, "gas"), (190, 1e5, "solid"), (213.15, 1e6, "solid"),
                                       (298.15, 7e6, "liquid"), (313.15, 1e7, "supercritical")])
def test_co2_phase_at(T, P, phase):
    assert td.phase_at("124-38-9", T, P)["phase"] == phase


def test_estimated_curves_are_flagged_and_missing_data_noted():
    tol = td.substance_info("톨루엔")["phase_diagram"]
    assert any(s["estimated"] for s in tol["series"]) and any("추정" in n for n in tol["notes"])
    zno = td.substance_info("산화아연")["phase_diagram"]
    assert zno["available"] is False and zno["notes"]


def run(rx, T=298.15, P=1e5):
    return td.calculate(rx, T, P)


def test_methanol_synthesis_matches_literature():
    r = run([S("이산화탄소", 1, "g", "reactant"), S("수소", 3, "g", "reactant"), S("메탄올", 1, "g", "product"), S("물", 1, "g", "product")])
    assert r["standard"]["dH"] / 1e3 == pytest.approx(-49.5, abs=1.5)
    assert r["standard"]["dS"] == pytest.approx(-177, abs=3)
    assert r["standard"]["dG"] / 1e3 == pytest.approx(3.5, abs=1.5)
    assert r["equation"] == "CO2(g) + 3 H2(g) → CH4O(g) + H2O(g)"


def test_pressure_lowers_gibbs_energy_when_gas_moles_decrease():
    rx = [S("CO2", 1, "g", "reactant"), S("H2", 3, "g", "reactant"), S("CH3OH", 1, "g", "product"), S("H2O", 1, "g", "product")]
    a, b = run(rx, 523.15, 1e5), run(rx, 523.15, 5e6)
    assert a["at_T"]["dG_std"] == pytest.approx(b["at_T"]["dG_std"])  # 표준 ΔG°는 압력과 무관
    expected = b["at_T"]["dG_std"] + td.R * 523.15 * (-2) * __import__("math").log(50)
    assert b["at_TP"]["dG"] == pytest.approx(expected) and b["at_TP"]["dG"] < a["at_TP"]["dG"]
    assert b["dn_gas"] == -2


def test_partial_pressure_overrides_total():
    rx = [S("N2", 1, "g", "reactant", pressure=2e5), S("H2", 3, "g", "reactant", pressure=6e5), S("NH3", 2, "g", "product", pressure=1e4)]
    r = run(rx, 700, 1e6)
    import math
    q = (0.1 ** 2) / (2 * 6 ** 3)
    assert r["at_TP"]["dG"] == pytest.approx(r["at_T"]["dG_std"] + td.R * 700 * math.log(q))


@pytest.mark.parametrize("rx,dH,dG", [
    ([S("메탄", 1, "g", "reactant"), S("산소", 2, "g", "reactant"), S("이산화탄소", 1, "g", "product"), S("물", 2, "l", "product")], -890.3, -817.9),
    ([S("질소", 1, "g", "reactant"), S("수소", 3, "g", "reactant"), S("암모니아", 2, "g", "product")], -91.8, -32.8),
    ([S("탄소", 1, "s", "reactant"), S("산소", 1, "g", "reactant"), S("이산화탄소", 1, "g", "product")], -393.5, -394.4),
])
def test_standard_reactions(rx, dH, dG):
    r = run(rx)
    assert r["standard"]["dH"] / 1e3 == pytest.approx(dH, abs=2)
    assert r["standard"]["dG"] / 1e3 == pytest.approx(dG, abs=2)


def test_temperature_dependence_water_boils_near_373K():
    r = run([S("물", 1, "l", "reactant"), S("물", 1, "g", "product")], 373.12)
    assert abs(r["at_T"]["dG_std"]) < 300  # J/mol
    assert [round(c["T"]) for c in r["equilibrium_T"] if not c["extrapolated"]] == [373]


def test_haber_equilibrium_temperature_and_extrapolation_flag():
    r = run([S("질소", 1, "g", "reactant"), S("수소", 3, "g", "reactant"), S("암모니아", 2, "g", "product")], 700)
    assert 440 < r["equilibrium_T"][0]["T"] < 470 and r["at_T"]["dG_std"] > 0
    lime = run([S("탄산칼슘", 1, "s", "reactant"), S("산화칼슘", 1, "s", "product"), S("이산화탄소", 1, "g", "product")], 1200)
    assert lime["extrapolated"] and 1050 < lime["equilibrium_T"][0]["T"] < 1250 and lime["at_T"]["dG_std"] < 0
    assert any("외삽" in i["message"] for i in lime["issues"])


def test_unbalanced_reaction_is_rejected_with_suggestion():
    with pytest.raises(td.ReactionError) as e:
        run([S("CO2", 1, "g", "reactant"), S("H2", 1, "g", "reactant"), S("CH3OH", 1, "g", "product"), S("H2O", 1, "g", "product")])
    assert "원소 수지" in e.value.issues[0]["message"] and e.value.suggestion == [1, 3, 1, 1]


def test_missing_or_suspicious_data_requires_manual_values():
    with pytest.raises(td.ReactionError) as e:
        run([S("CO2", 1, "s", "reactant"), S("CO2", 1, "g", "product")])
    assert any("표준생성엔탈피" in i["message"] for i in e.value.issues)
    with pytest.raises(td.ReactionError) as e:
        run([S("메탄올", 1, "s", "reactant"), S("메탄올", 1, "l", "product")])
    assert any("비정상적으로 작습니다" in i["message"] for i in e.value.issues)
    # 값을 직접 넣으면 데이터베이스 대신 그 값으로 계산한다 (입력값은 경로 확인용 임의 값)
    r = run([S("CO2", 1, "s", "reactant", Hf=-427.4, S0=70.6, Cp=50), S("CO2", 1, "g", "product")], 194.7, 101325)
    sp = r["species"][0]
    assert (sp["Hf_source"], sp["S0_source"], sp["Hf"], sp["S0"]) == ("직접 입력", "직접 입력", -427400.0, 70.6)
    assert r["standard"]["dH"] / 1e3 == pytest.approx(-393.474 + 427.4, abs=0.01)
    assert r["standard"]["dS"] == pytest.approx(213.8 - 70.6, abs=0.01)


def test_phase_mismatch_warning():
    r = run([S("물", 1, "l", "reactant"), S("물", 1, "g", "product")], 500)
    assert any(i["level"] == "warning" and "평형 상태는 기체" in i["message"] for i in r["issues"])
    # 기체를 전체 압력으로 판정했으면 분압 입력을 안내하고, 분압을 넣으면 경고가 사라진다
    rx = [S("CO2", 1, "g", "reactant"), S("H2", 3, "g", "reactant"), S("CH3OH", 1, "g", "product"), S("H2O", 1, "g", "product")]
    w = [i["message"] for i in run(rx, 523.15, 5e6)["issues"] if i["level"] == "warning"]
    assert any("분압을 넣어" in m for m in w)
    rx[3] = S("H2O", 1, "g", "product", pressure=5e5)
    assert not any("물" in i["message"] and "평형 상태" in i["message"] for i in run(rx, 523.15, 5e6)["issues"])


def test_balance_helper():
    assert td.balance([{"name": "옥탄", "side": "reactant"}, {"name": "O2", "side": "reactant"},
                       {"name": "CO2", "side": "product"}, {"name": "물", "side": "product"}]) == [2, 25, 16, 18]


@pytest.fixture()
def client(db):
    from app.main import app

    with TestClient(app) as c:
        yield c


def test_api_flow(client):
    assert client.get(f"{API}/materials/status").json()["available"] is True
    assert client.get(f"{API}/materials/suggest", params={"q": "메탄"}).json()[0]["ko"] == "메탄"
    d = client.get(f"{API}/materials/substance", params={"q": "이산화탄소"}).json()
    assert d["cas"] == "124-38-9" and d["phase_diagram"]["available"]
    r = client.get(f"{API}/materials/substance", params={"q": "없는물질이름xyz"})
    assert r.status_code == 404 and "message" in r.json()["detail"]
    assert client.get(f"{API}/materials/phase", params={"cas": "124-38-9", "T": 298.15, "P": 7e6}).json()["phase"] == "liquid"
    body = {"species": [S("CO2", 1, "g", "reactant"), S("H2", 3, "g", "reactant"), S("CH3OH", 1, "g", "product"), S("H2O", 1, "g", "product")],
            "T": 523.15, "P": 5e6}
    out = client.post(f"{API}/reactions/calculate", json=body).json()
    assert out["at_TP"]["dG"] < out["at_T"]["dG_std"] and len(out["curve"]) > 10
    bad = {**body, "species": [{**s, "coef": 1} for s in body["species"]]}
    r = client.post(f"{API}/reactions/calculate", json=bad)
    assert r.status_code == 422 and r.json()["detail"]["suggestion"] == [1, 3, 1, 1]
    assert client.post(f"{API}/reactions/calculate", json={**body, "T": -5}).status_code == 422
    assert client.post(f"{API}/reactions/balance", json={"species": bad["species"]}).json()["coefficients"] == [1, 3, 1, 1]


def test_api_reports_missing_library(client, monkeypatch):
    def boom():
        raise td.ThermoUnavailable("열역학 라이브러리가 설치되지 않았습니다.")
    monkeypatch.setattr(td, "_libs", boom)
    td._resolve.cache_clear()
    r = client.get(f"{API}/materials/substance", params={"q": "질소"})
    assert r.status_code == 503 and "설치" in r.json()["detail"]
    assert client.get(f"{API}/materials/status").json()["available"] is False
    assert client.get(f"{API}/health").status_code == 200  # 다른 기능은 영향 없음


# ------------------------------------------------------------------ 라디칼·화학식 검증
@pytest.mark.parametrize("q,cas,formula", [("OH", "3352-57-6", "OH"), ("하이드록실 라디칼", "3352-57-6", "OH"), ("hydroxyl radical", "3352-57-6", "OH"),
                                           ("CH3", "2229-07-4", "CH3"), ("NH2", "13770-40-6", "NH2"), ("CN", "2074-87-5", "CN"),
                                           ("H", "12385-13-6", "H")])
def test_radicals_resolve_to_neutral_species(q, cas, formula):
    md = td.resolve(q)
    assert (md["cas"], md["formula"], md["charge"], md.get("radical")) == (cas, formula, 0, True)


def test_every_radical_has_gas_thermo_data():
    for f, (cas, _, _) in td.RADICALS.items():
        p = td.properties(cas)
        assert p["Hf"]["g"] is not None and p["S0"]["g"] is not None, f


def test_formula_input_never_returns_a_different_compound():
    with pytest.raises(td.NotFound, match="다른 화학식"):
        td.resolve("C2")  # chemicals 는 에탄(C2H6)을 돌려주지만, 화학식이 다르므로 쓰지 않는다
    assert td.resolve("C2H5OH")["cas"] == "64-17-5" and td.resolve("NaCl")["cas"] == "7647-14-5"


def test_radical_reaction_uses_thermo_data():
    r = run([S("H2", 1, "g", "reactant"), S("O2", 1, "g", "reactant"), S("OH", 2, "g", "product")])
    assert r["standard"]["dH"] / 1e3 == pytest.approx(2 * 37.5, abs=0.5)  # 2 ΔHf°(OH), ATcT 37.5 kJ/mol
    assert all(s["radical"] for s in r["species"] if s["formula"] == "OH")
    with pytest.raises(td.ReactionError, match="기체 데이터만"):
        run([S("OH", 1, "l", "reactant"), S("OH", 1, "g", "product")])
    info = td.substance_info("OH")
    assert info["name_ko"] == "하이드록실 라디칼" and info["phase_diagram"]["available"] is False


# ------------------------------------------------------------------ 평형 조성
METHANOL = [S("이산화탄소", 1, "g", "reactant"), S("수소", 3, "g", "reactant"), S("메탄올", 1, "g", "product"), S("물", 1, "g", "product")]


def test_equilibrium_satisfies_K_and_matches_reference():
    import math
    T, P = 523.15, 5e6
    r = td.calculate(METHANOL, T, P, equilibrium=True)
    eq = r["equilibrium"]
    x = {s["formula"]: s["x"] for s in eq["species"]}
    kp = (x["CH4O"] * x["H2O"]) / (x["CO2"] * x["H2"] ** 3) * (P / 1e5) ** -2
    assert math.log10(kp) == pytest.approx(r["at_T"]["log10K"], abs=1e-6)
    # Cantera(GRI-Mech 3.0)로 같은 조건을 계산한 값: CO2 전환율 0.212
    assert eq["state"] == "equilibrium" and eq["conversion"]["이산화탄소(g)"] == pytest.approx(0.212, abs=0.01)


def test_equilibrium_haber_and_pressure_effect():
    rx = [S("질소", 1, "g", "reactant"), S("수소", 3, "g", "reactant"), S("암모니아", 2, "g", "product")]
    nh3 = lambda P: next(s["x"] for s in td.calculate(rx, 723.15, P, equilibrium=True)["equilibrium"]["species"] if s["formula"] == "H3N")  # noqa: E731
    # 이상기체 평형(Cantera 계산값 0.252). 실측 평형(약 0.35)은 비이상성 때문에 더 높다.
    assert nh3(2e7) == pytest.approx(0.252, abs=0.01)
    assert nh3(2e7) > nh3(1e6) > nh3(1e5)  # 르 샤틀리에: 기체 몰수가 줄어드는 반응은 고압에서 유리


def test_equilibrium_with_condensed_phase_is_all_or_nothing():
    rx = [S("탄산칼슘", 1, "s", "reactant"), S("산화칼슘", 1, "s", "product"), S("이산화탄소", 1, "g", "product")]
    hot = td.calculate(rx, 1250, 1e5, equilibrium=True)["equilibrium"]
    cold = td.calculate(rx, 1000, 1e5, equilibrium=True)["equilibrium"]
    assert hot["state"] == "complete" and hot["conversion"]["탄산칼슘(s)"] == pytest.approx(1)
    assert cold["state"] == "none" and cold["conversion"]["탄산칼슘(s)"] == pytest.approx(0, abs=1e-9)


def test_equilibrium_skipped_without_gases():
    r = td.calculate([S("구리", 1, "s", "reactant"), S("산화구리", 1, "s", "product"), S("산소", 0.5, "g", "reactant")], 500, 1e5, equilibrium=True)
    assert r["equilibrium"] is not None  # 산소가 기체라 계산됨
    assert td.equilibrium_composition([{"phase": "s", "coef": 1, "side": "reactant", "index": 0, "name": "a", "formula": "A"}], 1e5, 0.0) is None
