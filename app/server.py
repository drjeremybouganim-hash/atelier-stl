"""Serveur local de l'atelier STL. Lancement : python -m uvicorn server:app --app-dir app --port 8765"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))

# .env minimal (pas de dépendance) : lignes CLE=valeur
_env = ROOT / ".env"
if _env.exists():
    for line in _env.read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.strip().startswith("#"):
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))

from fastapi import FastAPI, HTTPException, UploadFile  # noqa: E402
from fastapi.responses import FileResponse, StreamingResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402
from pydantic import BaseModel  # noqa: E402

import agent  # noqa: E402
import library  # noqa: E402

SESSIONS = ROOT / "sessions"
SESSIONS.mkdir(exist_ok=True)
app = FastAPI(title="Atelier STL")
app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")
CLIENT = None  # remplacé par un client simulé dans les tests


def _session(sid: str) -> agent.Session:
    if not re.fullmatch(r"[a-f0-9]{12}", sid) or not (SESSIONS / sid).exists():
        raise HTTPException(404, "Session inconnue")
    return agent.Session(SESSIONS / sid)


def _safe(name: str) -> str:
    name = re.sub(r"[^\w.\-]+", "_", Path(name).name)
    if not name or name.startswith("."):
        raise HTTPException(400, "Nom de fichier invalide")
    return name


def _files(s: agent.Session) -> list[dict]:
    return [{"name": p.name, "size": p.stat().st_size, "mtime": p.stat().st_mtime_ns,
             "mesh": p.suffix.lower() == ".stl"} for p in sorted(s.files.iterdir()) if p.is_file()]


@app.get("/")
def index():
    return FileResponse(Path(__file__).parent / "static" / "index.html")


@app.get("/api/status")
def status():
    return {"cle_api": bool(os.environ.get("ANTHROPIC_API_KEY")) or CLIENT is not None, "modele": agent.MODEL}


class NewSession(BaseModel):
    titre: str = ""


@app.get("/api/sessions")
def sessions():
    out = []
    for d in SESSIONS.iterdir():
        m = d / "meta.json"
        if m.exists():
            out.append(json.loads(m.read_text(encoding="utf-8")))
    return sorted(out, key=lambda x: x["cree_le"], reverse=True)


@app.post("/api/sessions")
def new_session(body: NewSession):
    sid = uuid.uuid4().hex[:12]
    s = agent.Session(SESSIONS / sid)
    meta = {"id": sid, "titre": body.titre.strip() or "Nouvelle session",
            "cree_le": dt.datetime.now().isoformat(timespec="seconds")}
    s._dump("meta.json", meta)
    return meta


@app.get("/api/sessions/{sid}")
def get_session(sid: str):
    s = _session(sid)
    return {"meta": s._load("meta.json", {}), "display": s._load("display.json", []), "files": _files(s)}


@app.post("/api/sessions/{sid}/upload")
async def upload(sid: str, files: list[UploadFile]):
    s = _session(sid)
    saved = []
    for f in files:
        name = _safe(f.filename or "fichier")
        (s.files / name).write_bytes(await f.read())
        saved.append(name)
    return {"saved": saved, "files": _files(s)}


@app.get("/api/sessions/{sid}/files/{name}")
def get_file(sid: str, name: str):
    p = _session(sid).files / _safe(name)
    if not p.exists():
        raise HTTPException(404, "Fichier absent")
    return FileResponse(p, filename=p.name)


@app.get("/api/sessions/{sid}/renders/{name}")
def get_render(sid: str, name: str):
    p = _session(sid).renders / _safe(name)
    if not p.exists():
        raise HTTPException(404, "Image absente")
    return FileResponse(p)


class Chat(BaseModel):
    message: str


@app.post("/api/sessions/{sid}/chat")
def chat(sid: str, body: Chat):
    s = _session(sid)
    if not body.message.strip():
        raise HTTPException(400, "Message vide")
    meta = s._load("meta.json", {})
    if meta.get("titre") == "Nouvelle session":
        meta["titre"] = body.message.strip()[:60]
        s._dump("meta.json", meta)

    def gen():
        for ev in agent.run_turn(s, body.message.strip(), client=CLIENT):
            yield json.dumps(ev, ensure_ascii=False) + "\n"

    return StreamingResponse(gen(), media_type="application/x-ndjson")


@app.get("/api/library")
def get_library():
    return {"recettes": library.list_recipes(), "notes": library.list_notes()}


@app.get("/api/library/recettes/{rid}")
def get_recipe(rid: str):
    try:
        return library.read_recipe(rid)
    except FileNotFoundError:
        raise HTTPException(404, "Recette inconnue")


@app.get("/api/library/notes/{nid}")
def get_note(nid: str):
    try:
        return {"contenu": library.read_note(nid)}
    except FileNotFoundError:
        raise HTTPException(404, "Note inconnue")
