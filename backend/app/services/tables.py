"""CSV/XLSX 로딩과 수치 질의(벡터 검색이 아닌 데이터 직접 조회 경로).

LLM 이 임의 코드를 실행하지 않도록, 실행 가능한 연산은 제한된 질의 스펙(JSON)뿐이다:
{"target": 열, "agg": mean|sum|min|max|count|list, "filters": [{"column": 열, "op": "==|!=|>|>=|<|<=|contains", "value": 값}]}"""
import csv
import io
import re

from ..core.search import words

AGGS = {
    "max": r"최대|최고|가장 (높|큰|많)|max|highest|largest|best",
    "min": r"최소|최저|가장 (낮|작|적)|min|lowest|smallest",
    "sum": r"합계|총합|총\s|sum|total",
    "count": r"몇\s?(개|건|번|회)|개수|횟수|count|how many",
    "mean": r"평균|average|mean",
}
NUMERIC_HINT = r"수율|농도|온도|압력|수치|값|결과|얼마|몇|평균|최대|최소|최고|최저|합계|yield|value|how much|how many|average|mean|max|min|%"


def load_table(filename: str, data: bytes) -> tuple[list[str], list[list]]:
    """(열 이름, 행 목록)."""
    if filename.lower().endswith((".xlsx", ".xlsm")):
        import openpyxl

        ws = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True).worksheets[0]
        rows = [list(r) for r in ws.iter_rows(values_only=True) if any(c is not None for c in r)]
    else:
        text = data.decode("utf-8-sig", errors="replace")
        try:
            dialect = csv.Sniffer().sniff(text[:2000], delimiters=",;\t")
        except csv.Error:
            dialect = csv.excel
        rows = [r for r in csv.reader(io.StringIO(text), dialect) if any(c.strip() for c in r)]
    if not rows:
        return [], []
    header = [str(c).strip() if c is not None else f"col{i + 1}" for i, c in enumerate(rows[0])]
    return header, [list(r) + [None] * (len(header) - len(r)) for r in rows[1:]]


def to_num(v):
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v)
    if isinstance(v, str):
        m = re.fullmatch(r"\s*(-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)\s*%?\s*", v.replace(",", ""))
        if m:
            return float(m.group(1))
    return None


def numeric_columns(header, rows) -> list[int]:
    out = []
    for i in range(len(header)):
        vals = [r[i] for r in rows if r[i] not in (None, "")]
        if vals and sum(to_num(v) is not None for v in vals) >= 0.8 * len(vals):
            out.append(i)
    return out


def summarize_table(filename, header, rows) -> str:
    lines = [f"파일 {filename}: 열 {len(header)}개, 행 {len(rows)}개", "열: " + ", ".join(header)]
    for i in numeric_columns(header, rows):
        nums = [to_num(r[i]) for r in rows if to_num(r[i]) is not None]
        lines.append(f"{header[i]}: 최소 {min(nums):g}, 최대 {max(nums):g}, 평균 {sum(nums) / len(nums):.4g}")
    for r in rows[:3]:
        lines.append("예시 행: " + row_text(header, r))
    return "\n".join(lines)


def row_text(header, row) -> str:
    return "; ".join(f"{h}={v}" for h, v in zip(header, row) if v not in (None, ""))


def is_numeric_question(q: str) -> bool:
    return bool(re.search(NUMERIC_HINT, q.lower()))


def _norm(s) -> str:
    return re.sub(r"[\s_\-()%]+", "", str(s).lower())


def heuristic_spec(question: str, header, rows) -> dict | None:
    """LLM 없이 질문에서 질의 스펙을 만든다: 질문에 등장하는 열 이름 = 대상, 등장하는 범주 값 = 필터."""
    qn, qtok = _norm(question), {_norm(w) for w in words(question)}
    num_cols = numeric_columns(header, rows)
    cands = []  # 열 이름(괄호·단위 제외)이 질문에 등장하는 수치 열 — 가장 긴 이름을 고른다("온도" ⊂ "이온전도도")
    for i in num_cols:
        base = _norm(re.sub(r"\(.*?\)", "", header[i]))
        if base and base in qn:
            cands.append((len(base), -i, i))
    if not cands:
        return None
    target = max(cands)[2]
    tbase = _norm(re.sub(r"\(.*?\)", "", header[target]))
    filters = []
    for i, h in enumerate(header):
        if i in num_cols:
            continue
        for v in dict.fromkeys(str(r[i]).strip() for r in rows if r[i] not in (None, "")):
            vn = _norm(v)
            hit = (vn in qtok) if len(vn) <= 2 else (vn in qn)
            if not hit and len(vn) <= 2:  # "A 조건", "조건 A", "A조건" 같은 짧은 범주 값
                hit = bool(re.search(rf"(?<![a-z0-9]){re.escape(v.lower())}\s*{re.escape(_norm(h))}|{re.escape(_norm(h))}\s*{re.escape(v.lower())}(?![a-z0-9])",
                                     question.lower()))
            if hit:
                filters.append({"column": h, "op": "==", "value": v})
                break
    for i in num_cols:  # "습도 95%에서" 처럼 다른 수치 열의 값을 지정한 경우
        if i == target:
            continue
        base = re.sub(r"\(.*?\)", "", header[i]).strip()
        if _norm(base) in tbase and _norm(base) != tbase:
            continue
        m = base and re.search(rf"{re.escape(base.lower())}\s*(?:은|는|이|가|=|:)?\s*(-?\d+(?:\.\d+)?)", question.lower())
        if m:
            filters.append({"column": header[i], "op": "==", "value": m.group(1)})
    agg = next((a for a, pat in AGGS.items() if re.search(pat, question.lower())), None)
    if not filters and not agg:
        return None  # 조건도 집계도 없는 질문은 표 계산 대상이 아니다(노트 검색으로 답한다)
    return {"target": header[target], "agg": agg or "auto", "filters": filters}


def run_spec(spec: dict, header, rows) -> dict | None:
    """질의 스펙 실행. 반환: {value, agg, n, row_numbers, target, filters} (행 번호는 헤더 다음을 2행으로 센다)."""
    if spec.get("target") not in header:
        return None
    ti = header.index(spec["target"])
    sel = []
    for n, r in enumerate(rows):
        ok = True
        for f in spec.get("filters") or []:
            if f.get("column") not in header:
                return None
            cell = r[header.index(f["column"])]
            a, b = to_num(cell), to_num(f.get("value"))
            op = f.get("op", "==")
            if op in ("==", "!="):
                eq = (a == b) if (a is not None and b is not None) else _norm(cell) == _norm(f.get("value"))
                ok = eq if op == "==" else not eq
            elif op == "contains":
                ok = _norm(f.get("value")) in _norm(cell)
            elif a is None or b is None:
                ok = False
            else:
                ok = {">": a > b, ">=": a >= b, "<": a < b, "<=": a <= b}.get(op, False)
            if not ok:
                break
        if ok and to_num(r[ti]) is not None:
            sel.append((n + 2, to_num(r[ti])))
    if not sel:
        return {"value": None, "n": 0, "agg": spec.get("agg"), "row_numbers": [], "target": spec["target"],
                "filters": spec.get("filters") or []}
    vals = [v for _, v in sel]
    agg = spec.get("agg") or "auto"
    if agg == "auto":
        agg = "value" if len(vals) == 1 else "mean"
    rows_used = [n for n, _ in sel]
    if agg == "max":
        value = max(vals)
        rows_used = [n for n, v in sel if v == value]
    elif agg == "min":
        value = min(vals)
        rows_used = [n for n, v in sel if v == value]
    elif agg == "sum":
        value = sum(vals)
    elif agg == "count":
        value = float(len(vals))
    elif agg == "list":
        value = vals
    elif agg == "value":
        value = vals[0]
    else:
        agg, value = "mean", sum(vals) / len(vals)
    return {"value": value, "n": len(vals), "agg": agg, "row_numbers": rows_used[:50], "target": spec["target"],
            "filters": spec.get("filters") or []}


AGG_KO = {"mean": "평균", "max": "최댓값", "min": "최솟값", "sum": "합계", "count": "개수", "value": "값", "list": "값 목록"}


def format_result(filename: str, res: dict) -> str:
    cond = ", ".join(f"{f['column']}={f['value']}" if f.get("op", "==") == "==" else f"{f['column']} {f['op']} {f['value']}"
                     for f in res["filters"]) or "전체 행"
    v = res["value"]
    vs = ", ".join(f"{x:g}" for x in v) if isinstance(v, list) else (f"{v:.4g}" if isinstance(v, float) else str(v))
    return f"{filename}에서 {cond}인 {res['n']}개 행의 ‘{res['target']}’ {AGG_KO.get(res['agg'], res['agg'])}은(는) {vs}입니다."
