"""노트·파일 보조 기능: 미완료 항목 추출, 파일 버전 저장, 버전 비교."""
import difflib
import hashlib
import re

from sqlalchemy import select

from ..core.storage import get_storage
from ..models import File, FileVersion, Note, Todo
from . import indexer, tables

_TODO = re.compile(r"^\s*(?:[-*+]\s*\[ \]\s*(?P<a>.+)|(?:[-*+]\s*)?TODO\s*[:：]\s*(?P<b>.+))\s*$", re.I)


def extract_todos(body: str) -> list[str]:
    """노트 본문에서 미완료 체크박스(- [ ])와 "TODO:" 표기를 찾는다."""
    out = []
    for line in (body or "").splitlines():
        m = _TODO.match(line)
        if m:
            out.append((m.group("a") or m.group("b")).strip())
    return out


def todo_candidates(db) -> list[dict]:
    existing = {t.origin_ref for t in db.scalars(select(Todo).where(Todo.origin == "note")).all()}
    out = []
    for note in db.scalars(select(Note).order_by(Note.note_date.desc())).all():
        for text in extract_todos(note.body_md):
            ref = f"note:{note.id}:{hashlib.sha1(text.encode()).hexdigest()[:10]}"
            if ref not in existing:
                out.append({"ref": ref, "title": text, "note_id": note.id, "note_title": note.title,
                            "project_id": note.project_id, "note_date": str(note.note_date)})
    return out


def save_upload(db, *, filename: str, data: bytes, project_id=None, note_id=None, sensitive=False,
                source_note: str = "") -> dict:
    """같은 프로젝트에 같은 이름의 파일이 있으면 새 버전으로 저장한다.
    해시가 최신 버전과 같으면 저장하지 않고 중복으로 알린다. 이전 버전은 보존한다."""
    sha = hashlib.sha256(data).hexdigest()
    f = db.scalar(select(File).where(File.filename == filename, File.project_id == project_id))
    same_elsewhere = db.scalar(select(FileVersion).where(FileVersion.sha256 == sha))
    if f and f.versions and f.versions[-1].sha256 == sha:
        return {"status": "duplicate", "file": f, "version": f.versions[-1]}
    if f is None:
        f = File(filename=filename, project_id=project_id, note_id=note_id, kind=indexer.file_kind(filename),
                 sensitive=sensitive)
        db.add(f)
        db.flush()
        status = "new_file"
    else:
        status = "new_version"
        f.sensitive = f.sensitive or sensitive
        if note_id:
            f.note_id = note_id
    no = (f.versions[-1].version_no + 1) if f.versions else 1
    key = f"uploads/{f.id}/v{no}/{re.sub(r'[^0-9A-Za-z가-힣._-]', '_', filename)}"
    get_storage().put(key, data)
    fv = FileVersion(file_id=f.id, version_no=no, sha256=sha, size=len(data), storage_key=key, source_note=source_note)
    db.add(fv)
    db.commit()
    db.refresh(f)
    out = {"status": status, "file": f, "version": fv}
    if same_elsewhere and same_elsewhere.file_id != f.id:
        other = db.get(File, same_elsewhere.file_id)
        out["same_content_as"] = {"file_id": other.id, "filename": other.filename, "version": same_elsewhere.version_no}
    return out


def diff_versions(filename: str, a: bytes, b: bytes) -> dict:
    """두 버전의 간단한 변경 요약. 텍스트는 줄 단위, CSV/XLSX 는 행·열·셀 단위."""
    kind = indexer.file_kind(filename)
    if a == b:
        return {"kind": kind, "summary": "두 버전의 내용이 같습니다.", "details": []}
    if kind == "table":
        ha, ra = tables.load_table(filename, a)
        hb, rb = tables.load_table(filename, b)
        added_cols, removed_cols = [c for c in hb if c not in ha], [c for c in ha if c not in hb]
        common = [c for c in ha if c in hb]
        changed, details = 0, []
        for i in range(min(len(ra), len(rb))):
            for c in common:
                va, vb = ra[i][ha.index(c)], rb[i][hb.index(c)]
                if str(va) != str(vb):
                    changed += 1
                    if len(details) < 50:
                        details.append({"row": i + 2, "column": c, "before": str(va), "after": str(vb)})
        parts = [f"행 {len(ra)} → {len(rb)}개"]
        if len(rb) != len(ra):
            parts.append(f"({'+' if len(rb) > len(ra) else ''}{len(rb) - len(ra)}행)")
        if added_cols:
            parts.append(f"추가된 열: {', '.join(added_cols)}")
        if removed_cols:
            parts.append(f"삭제된 열: {', '.join(removed_cols)}")
        parts.append(f"값이 바뀐 셀 {changed}개")
        return {"kind": kind, "summary": " · ".join(parts), "details": details,
                "added_columns": added_cols, "removed_columns": removed_cols}
    if kind in ("code", "text"):
        la = a.decode("utf-8", errors="replace").splitlines()
        lb = b.decode("utf-8", errors="replace").splitlines()
        diff = list(difflib.unified_diff(la, lb, "이전", "이후", lineterm="", n=2))
        add = sum(1 for d in diff if d.startswith("+") and not d.startswith("+++"))
        rem = sum(1 for d in diff if d.startswith("-") and not d.startswith("---"))
        return {"kind": kind, "summary": f"{add}줄 추가 · {rem}줄 삭제", "details": diff[:400]}
    return {"kind": kind, "summary": f"바이너리 파일입니다. 크기 {len(a):,} → {len(b):,} 바이트 (내용 비교는 지원하지 않습니다).",
            "details": []}
