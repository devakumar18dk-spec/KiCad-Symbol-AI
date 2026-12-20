"""GET /api/plugin/download -- the KiCad plugin as a zip (plugin folder + INSTALL.txt), built from the repo copy."""

from __future__ import annotations

import io
import os
import zipfile

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response

router = APIRouter(prefix="/api/plugin", tags=["plugin"])

PLUGIN_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "kicad_plugin"))


def build_zip(root: str = PLUGIN_ROOT) -> bytes:
    if not os.path.isdir(os.path.join(root, "kicad_symbol_ai")):
        raise FileNotFoundError(root)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for base, dirs, files in os.walk(root):
            dirs[:] = sorted(d for d in dirs if d != "__pycache__")
            for fn in sorted(files):
                if fn.endswith((".pyc", ".bak", ".tmp")):
                    continue
                full = os.path.join(base, fn)
                z.write(full, "kicad-symbol-ai-plugin/" + os.path.relpath(full, root).replace(os.sep, "/"))
    return buf.getvalue()


@router.get("/download")
def download() -> Response:
    try:
        data = build_zip()
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="The plugin files are not part of this installation") from exc
    return Response(content=data, media_type="application/zip",
                    headers={"Content-Disposition": 'attachment; filename="kicad-symbol-ai-plugin.zip"'})
