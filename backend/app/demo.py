"""데모 데이터. 모든 항목은 가상의 예시이며, 문헌에는 [데모] 표시가 붙는다(실제 논문·DOI 가 아니다)."""
import io
from datetime import date, datetime, timedelta

from sqlalchemy import select

from .core import embedding as emb_mod
from .models import (FileVersion, InterestKeyword, InterestSet, Milestone, Note, PaperSet, PaperSummary, Project, Todo)
from .services import indexer, literature as lit, notes as notes_svc, papers as papers_svc

PAPERS = [
    ("Cu/ZnO 계면 구조가 CO2 수소화 메탄올 선택도에 미치는 영향", "데모 촉매 저널", 3, ["김데모", "이예시"],
     "CO2 hydrogenation to methanol over Cu/ZnO catalysts is limited by the reverse water-gas shift reaction. We synthesized a series of Cu/ZnO catalysts with controlled interface density by co-precipitation and measured their performance at 240 °C and 3 MPa. The catalyst with the highest interface density reached a methanol selectivity of 78% at 12% CO2 conversion. In situ spectroscopy indicates that formate intermediates are stabilized at the Cu-ZnO interface. These results provide a design guideline for methanol synthesis catalysts.",
     "CO2 수소화 메탄올 합성에서 Cu/ZnO 촉매는 역수성가스 전환 반응 때문에 선택도가 제한된다. 저자들은 공침법으로 계면 밀도를 조절한 Cu/ZnO 촉매를 합성하고 240 °C, 3 MPa에서 성능을 측정했다. 계면 밀도가 가장 높은 촉매는 CO2 전환율 12%에서 메탄올 선택도 78%를 보였다. in situ 분광 분석은 포메이트 중간체가 Cu-ZnO 계면에서 안정화됨을 시사하며, 메탄올 합성 촉매 설계 지침을 제공한다."),
    ("DFT 기반 In2O3 표면 산소 결함과 CO2 활성화 장벽 계산", "데모 계산화학 저널", 5, ["박모의"],
     "Oxygen vacancies on In2O3 are believed to be the active sites for CO2 hydrogenation. Using density functional theory simulation, we computed CO2 activation barriers on In2O3(110) surfaces with different vacancy concentrations. The barrier decreases from 1.21 eV to 0.74 eV as the vacancy concentration increases. Microkinetic modeling predicts an optimum vacancy coverage for methanol formation. The computational results suggest that vacancy engineering is a viable catalyst design strategy.",
     "In2O3의 산소 결함은 CO2 수소화의 활성점으로 여겨진다. 저자들은 밀도범함수이론(DFT) 시뮬레이션으로 결함 농도가 다른 In2O3(110) 표면의 CO2 활성화 장벽을 계산했다. 결함 농도가 높아질수록 장벽은 1.21 eV에서 0.74 eV로 낮아졌다. 미시동역학 모델은 메탄올 생성에 최적인 결함 피복률이 있음을 예측하며, 결함 제어가 유효한 촉매 설계 전략임을 시사한다."),
    ("공정 모사를 통한 CO2 기반 메탄올 플랜트의 기술경제성 분석", "데모 공정공학 저널", 8, ["최공정", "정모사"],
     "We present a process simulation of a CO2-to-methanol plant with a capacity of 100 kt per year. The simulation includes carbon capture, electrolytic hydrogen production and a recycle reactor loop. The estimated methanol production cost is dominated by hydrogen cost, which accounts for 72% of the total. A sensitivity analysis shows that the process becomes competitive when the hydrogen price falls below a threshold. The study identifies process optimization priorities for carbon capture and utilization.", None),
    ("메탄올 합성 촉매의 소결 비활성화: 100시간 내구성 실험", "데모 촉매 저널", 11, ["한내구"],
     "Catalyst deactivation by sintering limits the lifetime of Cu-based methanol synthesis catalysts. We performed 100 h durability experiments on Cu/ZnO/Al2O3 at 260 °C and 5 MPa and characterized the spent catalysts. CO2 conversion decreased from 18% to 13% and the mean Cu particle size increased from 8 nm to 14 nm. Adding a ZrO2 promoter suppressed the particle growth. The results quantify the contribution of sintering to deactivation.", None),
    ("기계학습으로 예측한 이종 촉매 흡착 에너지: 그래프 신경망 벤치마크", "arXiv (preprint)", 4, ["오학습", "윤그래프"],
     "Machine learning models can accelerate catalyst screening by predicting adsorption energies. We benchmark graph neural network architectures on a dataset of 120,000 adsorption energies for heterogeneous catalysis. The best model achieves a mean absolute error of 0.11 eV and outperforms previous state-of-the-art baselines. We analyze failure cases on bimetallic surfaces. The benchmark is released for the catalysis community.", None),
    ("CO2 전환 촉매 연구 동향: 최근 5년 리뷰", "데모 리뷰 저널", 14, ["서총설"],
     "This review summarizes recent progress in catalysis for CO2 conversion to fuels and chemicals. We cover thermal hydrogenation, electrochemical reduction and photocatalysis, and compare reported activity and selectivity. Challenges in catalyst stability and scale-up are discussed. An overview of emerging characterization methods is also provided.", None),
    ("금속유기골격체(MOF) 기반 탄소 포집 흡착제의 수분 안정성", "데모 재료 저널", 6, ["문골격"],
     "Metal-organic framework adsorbents for carbon capture often degrade under humid conditions. We prepared amine-functionalized MOF adsorbents and measured CO2 uptake before and after exposure to 80% relative humidity. The functionalized material retained 91% of its capacity after 50 cycles. Characterization shows that the framework structure is preserved. The adsorption performance is promising for post-combustion carbon capture application.", None),
    ("고분자 전해질 막의 화학적 열화 메커니즘과 불소 방출", "데모 전기화학 저널", 9, ["강전해", "임열화"],
     "Chemical degradation of polymer electrolyte membranes limits fuel cell durability. We conducted open-circuit voltage hold experiments at 90 °C and 30% relative humidity and measured the fluoride emission rate. The membrane thickness decreased by 22% after 200 h. Radical attack on the side chain is identified as the main degradation mechanism. Mitigation strategies using radical scavengers are evaluated.", None),
    ("촉매 연구자의 실험 노트 관행에 대한 정성 연구", "데모 과학사회학 저널", 12, ["노인터"],
     "How do catalysis researchers record failed experiments? We conducted a qualitative interview study with 24 researchers. Thematic analysis reveals that negative results are rarely documented in structured form. We discuss implications for research data management.", None),
    ("전기화학적 CO2 환원에서 Cu 나노입자 크기 효과", "데모 전기화학 저널", 2, ["조나노"],
     "The product selectivity of electrochemical CO2 reduction on copper depends on particle size. We synthesized Cu nanoparticle catalysts between 2 and 15 nm and measured Faradaic efficiency in an H-cell. Ethylene Faradaic efficiency reached 41% for 15 nm particles while smaller particles favored hydrogen evolution. The experiment establishes a size-selectivity relationship for electrochemistry of CO2.", None),
    ("촉매 반응기의 전산유체역학 시뮬레이션: 고정층 열점 예측", "데모 공정공학 저널", 16, ["유동해"],
     "Hot spots in fixed-bed reactors accelerate catalyst deactivation. We developed a computational fluid dynamics simulation coupled with reaction kinetics for methanol synthesis catalysis. The numerical model predicts a maximum hot-spot temperature of 271 °C at the inlet zone. Simulation results agree with measured axial temperature profiles within 3 K.", None),
    ("초록이 제공되지 않은 문헌 예시", "데모 저널", 7, ["무초록"], "", None),
]


def _pdf(title: str, pages: list[str]) -> bytes:
    import pymupdf as fitz

    doc = fitz.open()
    for i, body in enumerate(pages):
        page = doc.new_page()
        page.insert_text((50, 60), f"{title} ({i + 1}/{len(pages)})", fontname="korea", fontsize=13)
        page.insert_textbox(fitz.Rect(50, 85, 545, 800), body, fontname="korea", fontsize=10.5)
    return doc.tobytes()


def _xlsx(header, rows) -> bytes:
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(header)
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _csv(header, rows) -> bytes:
    return ("\n".join(",".join(map(str, r)) for r in [header] + rows) + "\n").encode("utf-8")


def _upload(db, when: date, **kw):
    res = notes_svc.save_upload(db, **kw)
    fv = db.get(FileVersion, res["version"].id)
    fv.created_at = datetime(when.year, when.month, when.day, 10, 0)
    db.commit()
    return res["file"]


def _add_optimize_to_existing(db, today: date | None) -> dict:
    """이전 버전에서 만든 데모 폴더에는 실험 최적화 데모가 없다 — 그것만 추가한다(다른 데이터는 건드리지 않음)."""
    from .models import OptCampaign

    p1 = db.scalar(select(Project).where(Project.name == "CO2 수소화 촉매 스크리닝"))
    if p1 is None or db.scalar(select(OptCampaign)) is not None:
        return {"skipped": True}
    from . import demo_optimize

    return {"skipped": True, "optimize": demo_optimize.seed(db, today or date.today(), p1.id, _upload)}


def seed(db, today: date | None = None) -> dict:
    """데모 데이터를 넣는다. 이미 프로젝트가 있으면 아무것도 하지 않는다."""
    if db.scalar(select(Project)) is not None:
        return _add_optimize_to_existing(db, today)
    today = today or date.today()
    d = lambda n: today - timedelta(days=n)  # noqa: E731
    first = today.replace(day=1)
    lm = lambda day: (first - timedelta(days=1)).replace(day=day)  # 지난달의 day일  # noqa: E731

    # --- 관심 영역 ---
    s = InterestSet(name="CO2 전환 촉매", is_active=True,
                    free_text="Cu 계열 촉매를 이용한 CO2 수소화 메탄올 합성과 촉매 비활성화 메커니즘을 연구합니다.",
                    keywords=[InterestKeyword(term="catalysis", term_ko="촉매", category_path="공학 > 화학공학", weight="high"),
                              InterestKeyword(term="CO2 hydrogenation", term_ko="CO2 수소화", weight="high", source="manual"),
                              InterestKeyword(term="methanol synthesis", term_ko="메탄올 합성", weight="normal", source="manual"),
                              InterestKeyword(term="carbon capture", term_ko="탄소 포집", category_path="공학 > 에너지공학", weight="low"),
                              InterestKeyword(term="density functional theory", term_ko="밀도범함수이론", category_path="화학 > 무기·물리화학", weight="low")])
    s2 = InterestSet(name="연료전지 막 내구성", keywords=[
        InterestKeyword(term="polymer electrolyte", term_ko="고분자 전해질", category_path="재료 > 고분자", weight="high"),
        InterestKeyword(term="fuel cell", term_ko="연료전지", category_path="공학 > 에너지공학", weight="normal")])
    db.add_all([s, s2])
    db.flush()

    # --- 문헌 (가상의 예시) ---
    embedder = emb_mod.get_embedder(db)
    for i, (title, journal, ago, authors, abstract, summary) in enumerate(PAPERS):
        p = papers_svc.upsert_paper(db, lit.PaperData(
            title=f"[데모] {title}", source="demo", authors=authors, journal=journal, published_date=d(ago),
            abstract=abstract, url=f"https://example.org/pensieve-demo/paper-{i + 1}"), embedder, is_demo=True)
        db.add(PaperSet(paper_id=p.id, set_id=s.id))
        if "전해질" in title or "연료" in title:
            db.add(PaperSet(paper_id=p.id, set_id=s2.id))
        if summary:
            db.add(PaperSummary(paper_id=p.id, model="demo", prompt_version="demo", summary=summary))

    # --- 프로젝트 1 ---
    p1 = Project(name="CO2 수소화 촉매 스크리닝", description="Cu/ZnO/Al2O3 계열 촉매의 메탄올 합성 조건 최적화",
                 status="active", start_date=d(90), end_date=today + timedelta(days=120),
                 keywords=["catalysis", "CO2 hydrogenation"],
                 milestones=[Milestone(title="촉매 3종 합성 완료", due_date=d(60), done=True),
                             Milestone(title="반응 조건 스크리닝 완료", due_date=d(10), done=True),
                             Milestone(title="학회 초록 제출", due_date=today + timedelta(days=30))])
    p2 = Project(name="고분자 전해질 막 내구성", description="PFSA 막의 가속 열화 시험과 이온전도도 추적",
                 status="on_hold", start_date=d(200), keywords=["polymer electrolyte", "fuel cell"],
                 milestones=[Milestone(title="가속 열화 시험 1차", due_date=d(120), done=True)])
    p3 = Project(name="산학 과제 (비공개)", description="민감 프로젝트 예시 — 내용이 외부 LLM으로 전송되지 않습니다.",
                 status="active", start_date=d(30), sensitive=True)
    db.add_all([p1, p2, p3])
    db.flush()

    notes = [
        Note(project_id=p1.id, title="Cu/ZnO/Al2O3 촉매 합성 (공침법)", note_date=d(75), tags=["합성", "공침법"],
             body_md="## 목적\n공침법으로 Cu/ZnO/Al2O3 촉매 CZA-1을 합성한다.\n\n## 절차 요약\n- 전구체 몰비 Cu:Zn:Al = 6:3:1\n- 침전 pH 7.0, 숙성 2시간\n- 소성 온도 350 °C, 4시간 (공기 분위기)\n\n## 관찰\n침전물 색이 청록색에서 소성 후 흑색으로 변함. 수득량 4.2 g.\n\nTODO: BET 비표면적 측정 의뢰",
             structured={"conditions": [{"name": "소성 온도", "value": "350", "unit": "°C"}, {"name": "소성 시간", "value": "4", "unit": "h"}],
                         "results": [{"name": "수득량", "value": "4.2", "unit": "g"}]}),
        Note(project_id=p1.id, title="반응 조건 스크리닝 1차", note_date=lm(12), tags=["스크리닝", "메탄올"],
             body_md="## 조건\n- A 조건: 220 °C, 3 MPa\n- B 조건: 240 °C, 3 MPa\n- C 조건: 260 °C, 5 MPa\n\nGHSV는 모두 6000 h⁻¹, H2/CO2 = 3.\n\n## 결과 요약\nB 조건에서 메탄올 수율이 가장 높았다. C 조건은 전환율은 높지만 CO 선택도가 올라가 수율이 떨어졌다. 원자료는 screening_results.csv 참고.\n\n- [ ] GC 검량선 다시 작성\n- [x] 반응기 누설 점검",
             structured={"conditions": [{"name": "GHSV", "value": "6000", "unit": "h-1"}], "results": []}),
        Note(project_id=p1.id, title="촉매 비활성화 관찰", note_date=lm(24), tags=["비활성화", "내구성"],
             body_md="C 조건(260 °C, 5 MPa)에서 50시간 연속 운전.\n\n- CO2 전환율이 18%에서 14%로 감소\n- 사용 후 촉매 XRD에서 Cu 결정 크기 9 nm → 13 nm 증가\n\n원인은 Cu 소결로 추정된다. ZrO2 조촉매 첨가를 검토하기로 함."),
        Note(project_id=p1.id, title="랩미팅 메모", note_date=d(5), tags=["미팅"],
             body_md="교수님 피드백\n1. In2O3 촉매를 비교군으로 추가할 것\n2. 다음 달 말까지 학회 초록 제출\n3. 비활성화 데이터는 100시간까지 연장\n\nTODO: In2O3 전구체 주문\n- [ ] 초록 초안 작성"),
        Note(project_id=p2.id, title="PFSA 막 캐스팅", note_date=d(180), tags=["막 제조"],
             body_md="이오노머 분산액을 유리판에 캐스팅하여 막을 제조.\n\n- 건조: 80 °C, 12시간\n- 열처리: 140 °C, 1시간\n- 최종 두께 25 μm\n\n두께 편차는 ±2 μm 이내."),
        Note(project_id=p2.id, title="이온전도도 측정", note_date=d(150), tags=["전도도", "EIS"],
             body_md="4전극 셀로 면내 이온전도도를 측정했다.\n\n80 °C, 상대습도 95%에서 M-1 샘플의 이온전도도는 0.092 S/cm.\n습도를 50%로 낮추면 0.031 S/cm로 감소했다. 원자료는 conductivity.xlsx."),
        Note(project_id=p2.id, title="가속 열화 시험 (OCV 유지)", note_date=d(125), tags=["내구성", "OCV"],
             body_md="90 °C, 상대습도 30%에서 OCV 유지 100시간.\n\n- 불소 방출률: 1.8 μg/cm²·h\n- 수소 투과 전류: 2.1 → 5.6 mA/cm²\n\n라디칼 포착제(CeO2) 첨가 막과 비교 예정.\n\n- [ ] CeO2 첨가 막 제조 일정 잡기"),
        Note(project_id=p3.id, title="비공개 시료 분석 메모", note_date=d(20), tags=["비공개"],
             body_md="위탁 시료 X-17의 열분해 개시 온도는 312 °C로 측정됨. 상세 조성은 계약상 비공개."),
    ]
    db.add_all(notes)
    db.commit()
    for n in notes:
        indexer.index_note(db, n)

    # --- 파일 (버전 포함) ---
    hdr = ["실험번호", "조건", "온도(°C)", "압력(MPa)", "전환율(%)", "수율(%)"]
    v1 = [["R01", "A", 220, 3, 8.1, 5.9], ["R02", "A", 220, 3, 8.5, 6.3], ["R03", "B", 240, 3, 12.4, 9.1],
          ["R04", "B", 240, 3, 12.0, 8.7], ["R05", "C", 260, 5, 18.2, 7.4]]
    v2 = v1[:3] + [["R04", "B", 240, 3, 12.0, 8.9], ["R05", "C", 260, 5, 18.2, 7.4], ["R06", "C", 260, 5, 17.6, 7.0],
                   ["R07", "B", 240, 3, 12.6, 9.3]]
    f_scr = _upload(db, lm(13), filename="screening_results.csv", data=_csv(hdr, v1), project_id=p1.id, note_id=notes[1].id)
    _upload(db, d(4), filename="screening_results.csv", data=_csv(hdr, v2), project_id=p1.id)
    code1 = ('"""GC 분석 결과에서 전환율과 수율을 계산한다."""\nimport csv\n\n\ndef conversion(co2_in, co2_out):\n'
             '    """CO2 전환율(%) = (입구 - 출구) / 입구 * 100"""\n    return (co2_in - co2_out) / co2_in * 100\n\n\n'
             'def methanol_yield(conv, selectivity):\n    """메탄올 수율(%) = 전환율 * 선택도 / 100"""\n    return conv * selectivity / 100\n').encode()
    _upload(db, lm(14), filename="gc_analysis.py", data=code1, project_id=p1.id)
    _upload(db, d(3), filename="gc_analysis.py", data=code1 + "\n\n# 내부 표준물질(N2) 보정을 추가함\ndef correct_with_internal_standard(area, n2_area):\n    return area / n2_area\n".encode(), project_id=p1.id)
    _upload(db, d(70), filename="GC_분석_프로토콜.pdf", project_id=p1.id, source_note="연구실 내부 문서",
            data=_pdf("GC 분석 프로토콜 (데모)", [
                "1. 장비\nTCD와 FID가 장착된 가스 크로마토그래프를 사용한다. 컬럼은 Porapak Q 와 Molecular Sieve 5A 를 직렬로 연결한다.\n\n2. 운전 조건\n오븐 온도는 60 °C에서 5분 유지 후 분당 10 °C로 180 °C까지 승온한다. 운반 기체는 헬륨이며 유량은 30 mL/min 이다.",
                "3. 검량\n표준 가스(CO2 20%, CO 5%, 메탄올 2%)를 3회 주입하여 검량선을 작성한다. 검량선의 결정계수는 0.999 이상이어야 한다.\n\n4. 주의 사항\n메탄올 응축을 막기 위해 반응기 출구에서 GC까지의 배관은 150 °C로 가열한다."]))
    xh = ["샘플", "온도(°C)", "습도(%)", "이온전도도(S/cm)"]
    xr = [["M-1", 80, 95, 0.092], ["M-1", 80, 50, 0.031], ["M-2", 80, 95, 0.085], ["M-2", 80, 50, 0.027], ["M-3", 80, 95, 0.101]]
    _upload(db, d(150), filename="conductivity.xlsx", data=_xlsx(xh, xr), project_id=p2.id, note_id=notes[5].id)
    from .models import File

    for f in db.scalars(select(File)).all():
        indexer.index_file(db, f)

    # --- 할 일 ---
    db.add_all([Todo(title="GC 검량용 표준 가스 재고 확인", priority="high", due_date=today, project_id=p1.id),
                Todo(title="학회 초록 초안 작성", priority="normal", due_date=today + timedelta(days=7), project_id=p1.id),
                Todo(title="연구실 안전교육 수료증 제출", priority="low", due_date=today),
                Todo(title="CZA-1 촉매 XRD 측정", priority="normal", due_date=d(2), project_id=p1.id, done=True)])
    db.commit()

    # --- 실험 최적화(초기 조건 없음 / 있음) ---
    from . import demo_optimize

    opt = demo_optimize.seed(db, today, p1.id, _upload)
    return {"projects": 3, "notes": len(notes), "papers": len(PAPERS), "screening_file_id": f_scr.id, "optimize": opt}
