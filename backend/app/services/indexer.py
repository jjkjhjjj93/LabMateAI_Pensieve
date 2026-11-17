"""RAG 인덱싱: 노트·PDF·표·코드·MSDS·법령을 청크로 나누고 임베딩한다.
청크 메타데이터: project_id, 작성일(doc_date), 파일명, 페이지, 버전, 행 범위."""
import ast
import io
import json
import re
import zipfile

from sqlalchemy import delete

from ..core import embedding as emb_mod
from ..core.storage import get_storage
from ..models import Chunk, File, FileVersion, Note, Project
from . import tables

KIND_BY_EXT = {
    "pdf": "pdf", "csv": "table", "tsv": "table", "xlsx": "table", "xlsm": "table",
    "py": "code", "ipynb": "code", "m": "code", "r": "code", "jl": "code", "js": "code", "ts": "code", "c": "code",
    "cpp": "code", "h": "code", "java": "code", "sh": "code", "f90": "code",
    "pptx": "slides", "txt": "text", "md": "text", "json": "text", "yaml": "text", "yml": "text", "log": "text",
    "png": "image", "jpg": "image", "jpeg": "image", "gif": "image", "tif": "image", "tiff": "image", "svg": "image",
    "bmp": "image", "webp": "image",
}
MAX_ROW_CHUNKS = 2000


def file_kind(filename: str) -> str:
    return KIND_BY_EXT.get(filename.rsplit(".", 1)[-1].lower() if "." in filename else "", "other")


def split_text(text: str, size: int = 900, overlap: int = 120) -> list[str]:
    """문단 경계를 우선하여 size 자 안팎으로 나눈다."""
    paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    out, cur = [], ""
    for p in paras:
        while len(p) > size:  # 아주 긴 문단
            out.append((cur + "\n\n" + p[:size]).strip() if cur else p[:size])
            cur, p = "", p[size - overlap:]
        if len(cur) + len(p) + 2 > size and cur:
            out.append(cur)
            cur = p
        else:
            cur = f"{cur}\n\n{p}" if cur else p
    if cur:
        out.append(cur)
    return out


def code_text(filename: str, data: bytes) -> str:
    """코드에서 파일명 + 주석 + docstring 만 뽑는다."""
    src = data.decode("utf-8", errors="replace")
    parts = [f"코드 파일 {filename}"]
    ext = filename.rsplit(".", 1)[-1].lower()
    if ext == "ipynb":
        try:
            for cell in json.loads(src).get("cells", []):
                body = "".join(cell.get("source", []))
                if cell.get("cell_type") == "markdown":
                    parts.append(body)
                else:
                    parts += re.findall(r"#\s?(.+)", body)
        except ValueError:
            pass
        return "\n".join(parts)
    if ext == "py":
        try:
            tree = ast.parse(src)
            for node in ast.walk(tree):
                if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    doc = ast.get_docstring(node)
                    name = getattr(node, "name", "module")
                    if doc:
                        parts.append(f"{name}: {doc}")
                    elif name != "module":
                        parts.append(f"정의: {name}")
        except SyntaxError:
            pass
    pat = {"m": r"%+\s?(.+)", "r": r"#+'?\s?(.+)", "py": r"#\s?(.+)", "sh": r"#\s?(.+)", "jl": r"#\s?(.+)",
           "f90": r"!\s?(.+)"}.get(ext, r"(?://|#)\s?(.+)")
    parts += [c.strip() for c in re.findall(pat, src) if len(c.strip()) > 2 and not c.startswith("!")]
    return "\n".join(parts)


def pptx_slides(data: bytes) -> list[tuple[int, str]]:
    out = []
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = sorted((n for n in z.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)),
                       key=lambda n: int(re.search(r"(\d+)\.xml", n).group(1)))
        for i, n in enumerate(names, 1):
            text = " ".join(re.findall(r"<a:t>([^<]*)</a:t>", z.read(n).decode("utf-8", errors="replace")))
            if text.strip():
                out.append((i, text))
    return out


def pdf_pages(data: bytes) -> list[tuple[int, str]]:
    import pymupdf as fitz

    with fitz.open(stream=data, filetype="pdf") as doc:
        return [(i + 1, page.get_text()) for i, page in enumerate(doc)]


def _add(db, chunks: list[dict], embedder, **common):
    if not chunks:
        return 0
    vecs = embedder.embed([c["text"] for c in chunks]) if embedder else [None] * len(chunks)
    for c, v in zip(chunks, vecs):
        db.add(Chunk(text=c["text"], meta=c.get("meta", {}), embedding=emb_mod.to_blob(v) if v is not None else None,
                     embed_model=embedder.name if embedder else "", **common))
    return len(chunks)


def _clear(db, source_types: tuple[str, ...], source_id: int):
    db.execute(delete(Chunk).where(Chunk.source_type.in_(source_types), Chunk.source_id == source_id))


def index_note(db, note: Note) -> int:
    _clear(db, ("note",), note.id)
    proj = db.get(Project, note.project_id) if note.project_id else None
    sensitive = bool(proj and proj.sensitive)
    body = note.body_md or ""
    st = note.structured or {}
    extra = []
    for key, label in (("conditions", "실험 조건"), ("results", "결과")):
        items = [f"{i.get('name')}={i.get('value')}{i.get('unit', '')}" for i in st.get(key, []) if i.get("name")]
        if items:
            extra.append(f"{label}: " + ", ".join(items))
    head = f"[노트] {note.title} ({note.note_date})" + (f" 태그: {', '.join(note.tags)}" if note.tags else "")
    pieces = split_text(body + ("\n\n" + "\n".join(extra) if extra else "")) or [""]
    chunks = [{"text": f"{head}\n{p}".strip(), "meta": {"title": note.title, "part": i + 1, "date": str(note.note_date)}}
              for i, p in enumerate(pieces)]
    n = _add(db, chunks, emb_mod.get_embedder(db, local_only=sensitive), source_type="note", source_id=note.id,
             project_id=note.project_id, doc_date=note.note_date, local_only=sensitive)
    db.commit()
    return n


def index_file(db, file: File) -> int:
    """파일의 최신 버전을 인덱싱한다(이전 버전의 청크는 교체)."""
    _clear(db, ("pdf", "table", "code", "text", "slides"), file.id)
    if not file.versions:
        db.commit()
        return 0
    fv: FileVersion = file.versions[-1]
    proj = db.get(Project, file.project_id) if file.project_id else None
    sensitive = bool(file.sensitive or (proj and proj.sensitive))
    data = get_storage().get(fv.storage_key)
    base = {"filename": file.filename, "version": fv.version_no, "date": str(fv.created_at.date())}
    kind, chunks = file_kind(file.filename), []
    stype = kind
    try:
        if kind == "pdf":
            for page, text in pdf_pages(data):
                for part in split_text(text, size=1200):
                    chunks.append({"text": f"[{file.filename} p.{page}]\n{part}", "meta": {**base, "page": page}})
        elif kind == "table":
            header, rows = tables.load_table(file.filename, data)
            if header:
                chunks.append({"text": tables.summarize_table(file.filename, header, rows), "meta": {**base, "summary": True}})
                for i, r in enumerate(rows[:MAX_ROW_CHUNKS]):
                    chunks.append({"text": f"[{file.filename} {i + 2}행] " + tables.row_text(header, r),
                                   "meta": {**base, "row": i + 2}})
        elif kind == "code":
            for part in split_text(code_text(file.filename, data)):
                chunks.append({"text": part, "meta": base})
        elif kind == "slides":
            for slide, text in pptx_slides(data):
                chunks.append({"text": f"[{file.filename} 슬라이드 {slide}]\n{text}", "meta": {**base, "page": slide}})
        elif kind == "text":
            for part in split_text(data.decode("utf-8", errors="replace")):
                chunks.append({"text": f"[{file.filename}]\n{part}", "meta": base})
    except Exception as e:  # noqa: BLE001 — 손상된 파일이 업로드 자체를 막지 않게 한다
        chunks = [{"text": f"[{file.filename}] (내용을 읽지 못했습니다: {type(e).__name__})", "meta": base}]
        stype = "text"
    n = _add(db, chunks, emb_mod.get_embedder(db, local_only=sensitive), source_type=stype, source_id=file.id,
             project_id=file.project_id, doc_date=fv.created_at.date(), local_only=sensitive)
    db.commit()
    return n


def index_msds(db, rec) -> int:
    _clear(db, ("msds",), rec.id)
    labels = {"ghs": "GHS 유해성 분류", "handling": "취급 및 보관", "first_aid": "응급조치", "exposure": "노출 방지"}
    chunks = []
    for key, label in labels.items():
        val = rec.sections.get(key)
        text = json.dumps(val, ensure_ascii=False) if isinstance(val, (dict, list)) else str(val or "")
        if text.strip() and text not in ("{}", "[]"):
            for part in split_text(text):
                chunks.append({"text": f"[MSDS {rec.substance} (CAS {rec.cas_no}) — {label}]\n{part}",
                               "meta": {"substance": rec.substance, "section": label, "source_url": rec.source_url,
                                        "date": str(rec.retrieved_at.date())}})
    n = _add(db, chunks, emb_mod.get_embedder(db), source_type="msds", source_id=rec.id, project_id=None,
             doc_date=rec.retrieved_at.date(), local_only=False)
    rec.indexed = True
    db.commit()
    return n


def index_law(db, law) -> int:
    _clear(db, ("law",), law.id)
    chunks = []
    for art in (law.content or {}).get("articles", []):
        text = f"{art.get('number', '')} {art.get('title', '')}\n{art.get('text', '')}".strip()
        for part in split_text(text):
            chunks.append({"text": f"[법령 {law.title}]\n{part}",
                           "meta": {"law": law.title, "article": art.get("number", ""), "source_url": law.source_url,
                                    "date": str(law.retrieved_at.date())}})
    n = _add(db, chunks, emb_mod.get_embedder(db), source_type="law", source_id=law.id, project_id=None,
             doc_date=law.retrieved_at.date(), local_only=False)
    law.indexed = True
    db.commit()
    return n


def rebuild_all(db, ctx=None) -> dict:
    from sqlalchemy import select

    from ..models import LawBookmark, MsdsRecord

    notes, files = db.scalars(select(Note)).all(), db.scalars(select(File)).all()
    total, n = len(notes) + len(files), 0
    for i, note in enumerate(notes):
        n += index_note(db, note)
        if ctx:
            ctx.update(progress=(i + 1) / max(total, 1), message=f"노트 {i + 1}/{len(notes)}")
    for i, f in enumerate(files):
        n += index_file(db, f)
        if ctx:
            ctx.update(progress=(len(notes) + i + 1) / max(total, 1), message=f"파일 {i + 1}/{len(files)}")
    for m in db.scalars(select(MsdsRecord).where(MsdsRecord.indexed.is_(True))).all():
        n += index_msds(db, m)
    for law in db.scalars(select(LawBookmark).where(LawBookmark.indexed.is_(True))).all():
        n += index_law(db, law)
    return {"chunks": n}
