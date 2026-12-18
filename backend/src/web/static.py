from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from starlette.responses import FileResponse

STATIC = Path(__file__).resolve().parent.parent.parent / "static"


def static_response(root: Path, path: str) -> FileResponse:
    """
    Resolves a request outside the API to a file of the built frontend inside `root`, else to the
    shell of the single page app. Everything sits behind the login, so nothing is meant for search
    engines and the shell is always `noindex`. `build.json` is never cached, so open pages notice a
    new build.
    """
    root = root.resolve()
    stripped = path.strip("/")
    if "\x00" in stripped:
        return _shell(root)
    candidate = (root / stripped).resolve()
    if candidate.is_relative_to(root) and candidate != root and candidate.is_file():
        relative = candidate.relative_to(root)
        if relative != Path("index.html"):
            headers = {"Cache-Control": "no-store"} if relative == Path("build.json") else None
            return FileResponse(candidate, headers=headers)
    return _shell(root)


def _shell(root: Path) -> FileResponse:
    """The shell of the single page app, never indexed."""
    return FileResponse(root / "index.html", headers={"X-Robots-Tag": "noindex, nofollow"})


def mount_frontend(app: FastAPI, root: Path) -> None:
    """Serves the built frontend from `root`, if it exists; paths below `/api` stay 404."""
    if not root.is_dir():
        return

    async def spa(path: str) -> FileResponse:
        if path.split("/", 1)[0] == "api":
            raise HTTPException(status_code=404)
        return static_response(root, path)

    app.mount("/assets", StaticFiles(directory=root / "assets", check_dir=False), name="assets")
    app.get("/{path:path}", include_in_schema=False)(spa)
