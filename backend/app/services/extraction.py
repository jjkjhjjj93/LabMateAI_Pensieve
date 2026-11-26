"""핵심 Figure·데이터 추출. 본문·캡션의 텍스트와 표에서 우선 추출한다.

- Figure/Table 목록: 캡션, 번호, 페이지 썸네일
- 파라미터: 실험 조건(온도·압력·농도·시간)과 수율·성능 지표. 각 값에 출처(페이지, Figure/표 번호)를 연결한다.
- 값의 이름을 문맥에서 분명히 알 수 없으면 "확인 필요"(needs_review)로 표시한다.
- 그래프 이미지 수치 판독은 선택 옵션이며, 결과는 항상 "확인 필요"다."""
import csv
import io
import re

from ..core import llm as llm_mod
from ..core.storage import get_storage
from ..models import ExtractedFigure, ExtractedParam, Extraction

CAPTION = re.compile(r"^\s*(?P<kind>fig(?:ure)?\.?|그림|table|표)\s*(?P<no>S?\d+[a-z]?)\s*[.:|]?\s*(?P<cap>.*)", re.I)
NUM = r"(-?\d+(?:\.\d+)?(?:\s*(?:±|\+/-)\s*\d+(?:\.\d+)?)?(?:\s*[-–~]\s*\d+(?:\.\d+)?)?)"
QUANTITIES = [  # (이름, 단위 정규식)
    ("온도", r"°\s?C|℃|K(?![a-zA-Z])"),
    ("압력", r"MPa|kPa|bar|atm|Torr|psi|Pa(?![a-zA-Z])"),
    ("농도", r"mol\s?/\s?L|mmol\s?/\s?L|mM|μM|µM|M(?![a-zA-Z])|wt\s?%|mol\s?%|vol\s?%|ppm|mg\s?/\s?mL|g\s?/\s?L"),
    ("시간", r"hours?|hrs?|h(?![a-zA-Z])|minutes?|min(?![a-zA-Z])|seconds?|s(?![a-zA-Z])|days?|시간|분(?![가-힣])|초(?![가-힣])"),
]
METRICS = [  # 이름이 문맥에 명시된 지표 → 신뢰도 높음
    ("수율", r"yield|수율"), ("선택도", r"selectivity|선택도"), ("전환율", r"conversion|전환율"),
    ("효율", r"efficiency|효율"), ("순도", r"purity|순도"), ("용량", r"capacity|용량"),
]
REF = re.compile(r"(Fig(?:ure)?\.?\s*S?\d+[a-z]?|Table\s*S?\d+|그림\s*\d+|표\s*\d+)", re.I)
GRAPH_LIMIT_NOTICE = ("그래프 이미지에서 읽은 수치는 축 눈금 해석에 따른 추정값입니다. 오차가 클 수 있으므로 "
                      "모든 값이 ‘확인 필요’로 표시되며, 반드시 원문과 대조해 검증하세요.")


def _sentences(text: str) -> list[str]:
    flat = re.sub(r"(?<![.:!?])\n", " ", text)
    return [s.strip() for s in re.split(r"(?<=[.!?。])\s+|\n", flat) if s.strip()]


def extract_params_from_text(text: str, page: int) -> list[dict]:
    out, seen = [], set()
    for sent in _sentences(text):
        if len(sent) > 600:
            continue
        ref = REF.search(sent)
        src = re.sub(r"\s+", " ", ref.group(1)) if ref else ""
        for name, kw in METRICS:  # "yield of 85%", "수율 85 %", "85% yield"
            for m in re.finditer(rf"(?:{kw})[^.;%\d]{{0,40}}?{NUM}\s*(%|mAh\s?/\s?g|mA\s?h\s?g-1)|{NUM}\s*(%)\s*(?:{kw})", sent, re.I):
                val, unit = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4))
                key = (name, val, unit, page)
                if key not in seen:
                    seen.add(key)
                    out.append({"name": name, "value": val.strip(), "unit": unit, "context": sent[:300],
                                "source_page": page, "source_ref": src, "method": "text", "needs_review": False})
        for name, unit_pat in QUANTITIES:
            for m in re.finditer(rf"(?<![\w.]){NUM}\s?({unit_pat})", sent):
                val, unit = m.group(1).strip(), m.group(2)
                if name == "시간" and unit in ("s", "h") and not re.search(r"\bfor\b|during|after|동안|간\b", sent, re.I):
                    continue  # 단위 한 글자는 오탐이 많다
                key = (name, val, unit, page)
                if key in seen:
                    continue
                seen.add(key)
                # 조건 이름이 문맥에 명시됐는지(예: "at 80 °C", "under 2 MPa")에 따라 신뢰도를 정한다
                explicit = bool(re.search(r"\b(at|under|for|of|to)\s+$|(에서|으로|동안)\s*$", sent[:m.start()][-12:], re.I)
                                or re.search(r"temperature|pressure|concentration|온도|압력|농도|시간", sent, re.I))
                out.append({"name": name, "value": val, "unit": unit, "context": sent[:300], "source_page": page,
                            "source_ref": src, "method": "text", "needs_review": not explicit})
    return out


def find_captions(text: str, page: int) -> list[dict]:
    out, lines = [], text.splitlines()
    for i, line in enumerate(lines):
        m = CAPTION.match(line)
        if not m or (not m.group("cap").strip() and i + 1 >= len(lines)):
            continue
        # 본문 중의 "Figure 2 shows ..." 같은 문장은 제외: 캡션은 번호 뒤에 구두점이 오거나 줄이 짧다
        after = line[m.end("no"):m.end("no") + 2]
        if not re.match(r"\s*[.:|]", after) and len(line) > 120:
            continue
        cap = m.group("cap").strip()
        j = i + 1
        while j < len(lines) and len(cap) < 400 and lines[j].strip() and not CAPTION.match(lines[j]):
            cap += " " + lines[j].strip()
            j += 1
        kind = "table" if m.group("kind").lower() in ("table", "표") else "figure"
        out.append({"kind": kind, "figure_no": m.group("no"), "caption": cap[:600], "page": page})
    return out


def run(db, ctx, extraction_id: int) -> dict:
    import pymupdf as fitz

    ex = db.get(Extraction, extraction_id)
    ex.status = "running"
    db.commit()
    storage = get_storage()
    data = storage.get(ex.storage_key)
    figures, params, seen_fig, graph_notes = [], [], set(), []
    with fitz.open(stream=data, filetype="pdf") as doc:
        n_pages = len(doc)
        for i, page in enumerate(doc):
            pno = i + 1
            ctx.update(progress=0.9 * pno / n_pages, message=f"{pno}/{n_pages} 페이지 분석 중")
            text = page.get_text()
            caps = [c for c in find_captions(text, pno) if (c["kind"], c["figure_no"]) not in seen_fig]
            thumb_key = ""
            if caps:
                thumb_key = f"extractions/{ex.id}/page{pno}.png"
                storage.put(thumb_key, page.get_pixmap(matrix=fitz.Matrix(0.6, 0.6)).tobytes("png"))
            for c in caps:
                seen_fig.add((c["kind"], c["figure_no"]))
                label = ("Table " if c["kind"] == "table" else "Figure ") + c["figure_no"]
                figures.append(ExtractedFigure(extraction_id=ex.id, kind=c["kind"], figure_no=c["figure_no"],
                                               caption=c["caption"], page=pno, thumbnail_key=thumb_key,
                                               source_ref=f"{ex.source_note} · p.{pno} · {label}"))
            params += extract_params_from_text(text, pno)
            try:  # 표: 머리글이 있는 작은 표의 셀을 값으로 뽑는다(항상 확인 필요)
                for t_i, tab in enumerate(page.find_tables().tables[:5]):
                    rows = tab.extract()
                    if not rows or len(rows) < 2 or len(rows) > 15:
                        continue
                    tcap = next((c for c in caps if c["kind"] == "table"), None)
                    ref = f"Table {tcap['figure_no']}" if tcap else f"표(p.{pno}-{t_i + 1})"
                    header = [str(h or "").strip() for h in rows[0]]
                    for r in rows[1:]:
                        rowname = str(r[0] or "").strip()
                        for h, cell in zip(header[1:], r[1:]):
                            cell = str(cell or "").strip()
                            if h and re.fullmatch(r"-?\d+(?:\.\d+)?\s*%?", cell):
                                params.append({"name": f"{h} ({rowname})" if rowname else h, "value": cell.rstrip("%").strip(),
                                               "unit": "%" if cell.endswith("%") else "", "context": " | ".join(map(str, r)),
                                               "source_page": pno, "source_ref": ref, "method": "table", "needs_review": True})
            except Exception:  # noqa: BLE001 — 표 인식 실패는 텍스트 추출 결과에 영향을 주지 않는다
                pass
            if ex.options.get("read_graphs") and any(c["kind"] == "figure" for c in caps):
                params += _read_graph(db, page, pno, [c for c in caps if c["kind"] == "figure"], graph_notes)
    for f in figures:
        db.add(f)
    for p in params[:500]:
        db.add(ExtractedParam(extraction_id=ex.id, **p))
    if ex.options.get("read_graphs"):
        vision = llm_mod.get_vision_llm(db)
        ex.options = {**ex.options, "graph_model": f"{vision.name}:{vision.model}" if vision else "", "graph_notes": graph_notes[:20]}
    ex.status = "done"
    db.commit()
    return {"figures": len(figures), "params": min(len(params), 500)}


GRAPH_SYSTEM = """그래프 이미지에서 읽을 수 있는 주요 데이터 점을 JSON 배열로만 출력하세요.
[{"name":"계열 또는 지표 이름","value":"수치","unit":"단위","figure":"Figure 번호"}]
축 눈금으로 확실히 읽을 수 있는 값만 넣고, 읽을 수 없으면 [] 를 출력합니다. 값을 지어내지 않습니다."""


def _read_graph(db, page, pno: int, caps: list[dict], notes: list[str]) -> list[dict]:
    """그래프 판독. 실패하면 이유를 notes 에 남긴다(모델이 이미지를 지원하지 않는 경우 등)."""
    import pymupdf as fitz

    llm = llm_mod.get_vision_llm(db)
    if llm is None:
        notes.append("그래프 판독용 LLM이 설정되지 않아 건너뛰었습니다. 설정 → LLM → 그래프 판독용 모델을 확인하세요.")
        return []
    try:
        img = page.get_pixmap(matrix=fitz.Matrix(1.5, 1.5)).tobytes("png")
        raw = llm.complete(GRAPH_SYSTEM, "캡션: " + " / ".join(c["caption"][:200] for c in caps), max_tokens=1500, image_png=img)
    except llm_mod.LLMError as e:
        notes.append(f"p.{pno} 그래프 판독 실패 ({llm.model}): {e}")
        return []
    try:
        items = llm_mod.parse_json(raw)
    except ValueError:
        notes.append(f"p.{pno}: {llm.model}의 응답이 JSON 형식이 아니라 읽지 못했습니다. 이미지 입력을 지원하는 다른 모델을 골라 보세요.")
        return []
    if not isinstance(items, list):
        items = []
    return [{"name": str(it.get("name", ""))[:200], "value": str(it.get("value", ""))[:200], "unit": str(it.get("unit", ""))[:50],
             "context": f"그래프 이미지 판독(추정값, {llm.model})", "source_page": pno,
             "source_ref": str(it.get("figure") or f"Figure {caps[0]['figure_no']}")[:200], "method": "graph",
             "needs_review": True} for it in items if isinstance(it, dict) and it.get("value")]


COLUMNS = [("name", "항목"), ("value", "값"), ("unit", "단위"), ("source_page", "페이지"), ("source_ref", "출처(Figure/표)"),
           ("method", "추출 방식"), ("status", "상태"), ("context", "문맥")]


def _rows(ex: Extraction):
    for p in ex.params:
        status = "검증됨" if p.verified_by_user else ("확인 필요" if p.needs_review else "자동 추출")
        yield [p.name, p.value, p.unit, p.source_page, p.source_ref, p.method, status, p.context]


def export_csv(ex: Extraction) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([label for _, label in COLUMNS])
    w.writerows(_rows(ex))
    return ("﻿" + buf.getvalue()).encode("utf-8")  # Excel 한글 호환 BOM


def export_xlsx(ex: Extraction) -> bytes:
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "파라미터"
    ws.append([label for _, label in COLUMNS])
    for r in _rows(ex):
        ws.append(r)
    ws2 = wb.create_sheet("Figure 목록")
    ws2.append(["종류", "번호", "페이지", "캡션", "출처"])
    for f in ex.figures:
        ws2.append([f.kind, f.figure_no, f.page, f.caption, f.source_ref])
    ws3 = wb.create_sheet("출처")
    ws3.append(["문서", ex.title])
    ws3.append(["원본 출처", ex.source_note])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
