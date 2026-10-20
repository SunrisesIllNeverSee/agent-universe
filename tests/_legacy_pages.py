"""Test-only: serve the retired classic pages that stay in the repo.

Slice 9 (owner R1/R2, 2026-10-20) made /shell and /meetings 301-redirect to /app. The files
frontend/shell.html (the P3 verification artifact) and frontend/meetings.html are kept, and the
browser tests that pin the P3 shell guarantees and the CIVITAS procedure screen still drive them.
Those tests run their own throwaway server; this puts the two files back at their old paths on
THAT server only. The product app is not touched, and its real redirects are tested separately
(tests/test_p7_slice9.py).
"""
from pathlib import Path

from fastapi.responses import FileResponse
from fastapi.routing import APIRoute


def mount_retired_pages(app, frontend_dir) -> None:
    frontend = Path(frontend_dir)

    async def shell():
        return FileResponse(frontend / "shell.html")

    async def meetings():
        return FileResponse(frontend / "meetings.html")

    # first in the list, so they win over the redirect routes of the real app
    app.router.routes.insert(0, APIRoute("/shell", shell, methods=["GET"]))
    app.router.routes.insert(0, APIRoute("/meetings", meetings, methods=["GET"]))
