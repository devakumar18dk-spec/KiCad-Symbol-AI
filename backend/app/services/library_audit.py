"""Audit uploaded KiCad library files (``.kicad_mod``, ``.kicad_sym`` or a ``.zip`` of them) with klc_lint.

Nothing is written to disk and nothing is executed: the bytes are decoded and parsed in memory, with hard limits so a
hostile zip cannot exhaust memory (member count, per-file size, total uncompressed size)."""

from __future__ import annotations

import io
import posixpath
import zipfile
from dataclasses import dataclass, field

from app.services import klc_lint

MAX_FILE_BYTES = 2_000_000
MAX_ZIP_MEMBERS = 500
MAX_ZIP_TOTAL = 30_000_000
MAX_UPLOAD_FILES = 50
SUFFIXES = (".kicad_mod", ".kicad_sym")


class AuditLimitError(ValueError):
    """Upload is too big / has too many members."""


@dataclass
class FileReport:
    name: str
    kind: str                       # footprint | symbol | skipped
    items: list[dict] = field(default_factory=list)   # one per footprint / symbol: {name, findings, summary}
    error: str | None = None


def _decode(data: bytes) -> str:
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise klc_lint.LintInputError("File is not UTF-8 text") from exc


def audit_text(name: str, text: str) -> FileReport:
    lower = name.lower()
    try:
        if lower.endswith(".kicad_mod"):
            f = klc_lint.lint_footprint(text, name)
            stem = posixpath.splitext(posixpath.basename(name))[0]
            return FileReport(name, "footprint", [{"name": stem, "findings": [x.as_dict() for x in f], "summary": klc_lint.summarize(f)}])
        res = klc_lint.lint_symbol_lib(text)
        items = [{"name": n, "findings": [x.as_dict() for x in f], "summary": klc_lint.summarize(f)} for n, f in res.items()]
        return FileReport(name, "symbol", items)
    except klc_lint.LintInputError as exc:
        return FileReport(name, "footprint" if lower.endswith(".kicad_mod") else "symbol", error=str(exc))


def audit_files(files: list[tuple[str, bytes]]) -> list[FileReport]:
    if len(files) > MAX_UPLOAD_FILES:
        raise AuditLimitError(f"At most {MAX_UPLOAD_FILES} files per upload")
    reports: list[FileReport] = []
    for name, data in files:
        base = posixpath.basename(name.replace("\\", "/")) or "file"
        if base.lower().endswith(".zip"):
            reports.extend(_audit_zip(base, data))
        elif base.lower().endswith(SUFFIXES):
            if len(data) > MAX_FILE_BYTES:
                reports.append(FileReport(base, "skipped", error=f"Larger than {MAX_FILE_BYTES // 1_000_000} MB"))
                continue
            try:
                reports.append(audit_text(base, _decode(data)))
            except klc_lint.LintInputError as exc:
                reports.append(FileReport(base, "skipped", error=str(exc)))
        else:
            reports.append(FileReport(base, "skipped", error="Not a .kicad_mod, .kicad_sym or .zip file"))
    return reports


def _audit_zip(zname: str, data: bytes) -> list[FileReport]:
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        return [FileReport(zname, "skipped", error="Not a valid zip file")]
    infos = [i for i in z.infolist() if not i.is_dir()]
    if len(infos) > MAX_ZIP_MEMBERS:
        raise AuditLimitError(f"{zname}: more than {MAX_ZIP_MEMBERS} files inside")
    wanted = [i for i in infos if i.filename.lower().endswith(SUFFIXES)]
    if sum(i.file_size for i in wanted) > MAX_ZIP_TOTAL:
        raise AuditLimitError(f"{zname}: library files add up to more than {MAX_ZIP_TOTAL // 1_000_000} MB")
    out: list[FileReport] = []
    for i in sorted(wanted, key=lambda x: x.filename):
        label = f"{zname}/{i.filename}"
        if i.file_size > MAX_FILE_BYTES:
            out.append(FileReport(label, "skipped", error=f"Larger than {MAX_FILE_BYTES // 1_000_000} MB"))
            continue
        with z.open(i) as fh:
            raw = fh.read(MAX_FILE_BYTES + 1)   # trust the bytes read, not the size the header claims
        if len(raw) > MAX_FILE_BYTES:
            out.append(FileReport(label, "skipped", error="File grows past the size limit"))
            continue
        try:
            rep = audit_text(i.filename, _decode(raw))
        except klc_lint.LintInputError as exc:
            rep = FileReport(i.filename, "skipped", error=str(exc))
        rep.name = label
        out.append(rep)
    if not wanted:
        out.append(FileReport(zname, "skipped", error="No .kicad_mod or .kicad_sym files inside"))
    return out


def totals(reports: list[FileReport]) -> dict:
    t = {"files": len(reports), "items": 0, "error": 0, "warning": 0, "info": 0, "unreadable": 0, "clean_items": 0}
    for r in reports:
        if r.error:
            t["unreadable"] += 1
        for it in r.items:
            t["items"] += 1
            for k in ("error", "warning", "info"):
                t[k] += it["summary"][k]
            t["clean_items"] += int(it["summary"]["error"] == 0 and it["summary"]["warning"] == 0)
    return t
