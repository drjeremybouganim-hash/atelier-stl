"""Bibliothèque : recettes versionnées, notes de brainstorming, conventions."""
from __future__ import annotations

import datetime as dt
import re
import shutil
import unicodedata
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent / "library"
RECETTES = ROOT / "recettes"
NOTES = ROOT / "notes"
CONVENTIONS = ROOT / "conventions.yaml"

CHAMPS = ["nom", "categorie", "description", "entrees", "parametres", "etapes", "controles", "doleances"]


def slug(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")[:60] or "sans-nom"


def _norm(s: str) -> str:
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()


def conventions_text() -> str:
    return CONVENTIONS.read_text(encoding="utf-8") if CONVENTIONS.exists() else ""


# ------------------------------------------------------------------ recettes
def list_recipes() -> list[dict]:
    out = []
    for d in sorted(RECETTES.iterdir()) if RECETTES.exists() else []:
        f = d / "recette.yaml"
        if f.exists():
            r = yaml.safe_load(f.read_text(encoding="utf-8"))
            out.append({"id": r["id"], "nom": r["nom"], "version": r.get("version", 1),
                        "statut": r.get("statut", "brouillon"), "categorie": r.get("categorie", ""),
                        "description": r.get("description", ""), "code": (d / "code.py").exists(),
                        "cas_valides": len(r.get("cas_valides") or [])})
    return out


def read_recipe(rid: str) -> dict:
    d = RECETTES / slug(rid)
    f = d / "recette.yaml"
    if not f.exists():
        raise FileNotFoundError(f"Recette inconnue : {rid}")
    r = yaml.safe_load(f.read_text(encoding="utf-8"))
    r["code"] = (d / "code.py").read_text(encoding="utf-8") if (d / "code.py").exists() else None
    r["annexes"] = {p.name: p.read_text(encoding="utf-8") for p in sorted(d.iterdir())
                    if p.is_file() and p.name not in ("recette.yaml", "code.py")}
    return r


def save_recipe(data: dict, code: str | None = None, cas: str | None = None, changement: str = "",
                auteur: str = "Jeremy") -> dict:
    """Crée la recette ou en enregistre une nouvelle version (l'ancienne est archivée)."""
    rid = slug(data.get("id") or data["nom"])
    d = RECETTES / rid
    f = d / "recette.yaml"
    today = dt.date.today().isoformat()
    if f.exists():
        old = yaml.safe_load(f.read_text(encoding="utf-8"))
        arch = d / "versions" / f"v{old.get('version', 1)}"
        arch.mkdir(parents=True, exist_ok=True)
        shutil.copy2(f, arch / "recette.yaml")
        if (d / "code.py").exists():
            shutil.copy2(d / "code.py", arch / "code.py")
        r = dict(old)
        r["version"] = old.get("version", 1) + 1
    else:
        d.mkdir(parents=True, exist_ok=True)
        r = {"id": rid, "version": 1, "statut": "brouillon", "auteur": auteur, "cree_le": today,
             "cas_valides": [], "historique": []}
    for k in CHAMPS:
        if data.get(k) is not None:
            r[k] = data[k]
    missing = [k for k in ("nom", "description", "etapes") if not r.get(k)]
    if missing:
        raise ValueError(f"Champs obligatoires manquants : {missing}")
    if cas:
        r.setdefault("cas_valides", []).append({"date": today, "cas": cas, "version": r["version"]})
    r.setdefault("historique", []).append({"version": r["version"], "date": today,
                                           "changement": changement or "création"})
    # une recette n'est « validée » qu'avec du code et au moins 3 cas réels
    has_code = bool(code) or (d / "code.py").exists()
    r["statut"] = "validée" if has_code and len(r.get("cas_valides") or []) >= 3 else "brouillon"
    f.write_text(yaml.safe_dump(r, allow_unicode=True, sort_keys=False, width=110), encoding="utf-8")
    if code:
        (d / "code.py").write_text(code, encoding="utf-8")
    return {"id": rid, "version": r["version"], "statut": r["statut"], "cas_valides": len(r["cas_valides"])}


# ------------------------------------------------------------------ notes
def list_notes() -> list[dict]:
    out = []
    for p in sorted(NOTES.glob("*.md")) if NOTES.exists() else []:
        head = p.read_text(encoding="utf-8").split("\n", 4)
        meta = {l.split(":", 1)[0].strip(): l.split(":", 1)[1].strip() for l in head[:3] if ":" in l}
        out.append({"id": p.stem, "titre": meta.get("titre", p.stem), "objet": meta.get("objet", ""),
                    "date": meta.get("date", "")})
    return out


def read_note(nid: str) -> str:
    p = NOTES / f"{slug(nid)}.md"
    if not p.exists():
        raise FileNotFoundError(f"Note inconnue : {nid}")
    return p.read_text(encoding="utf-8")


def save_note(titre: str, objet: str, contenu: str) -> dict:
    NOTES.mkdir(parents=True, exist_ok=True)
    nid = slug(titre)
    p = NOTES / f"{nid}.md"
    today = dt.date.today().isoformat()
    if p.exists():  # on complète, on n'écrase pas
        p.write_text(p.read_text(encoding="utf-8").rstrip() + f"\n\n## Ajout du {today}\n\n{contenu.strip()}\n",
                     encoding="utf-8")
    else:
        p.write_text(f"titre: {titre}\nobjet: {objet}\ndate: {today}\n\n{contenu.strip()}\n", encoding="utf-8")
    return {"id": nid}


# ------------------------------------------------------------------ recherche
def search(query: str, k: int = 5) -> list[dict]:
    words = [w for w in re.split(r"\W+", _norm(query)) if len(w) > 2]
    res = []
    for r in list_recipes():
        text = _norm((RECETTES / r["id"] / "recette.yaml").read_text(encoding="utf-8"))
        score = sum(text.count(w) for w in words) + 5 * sum(w in _norm(r["nom"]) for w in words)
        if score:
            res.append({"type": "recette", "score": score, **r})
    for n in list_notes():
        text = _norm((NOTES / f"{n['id']}.md").read_text(encoding="utf-8"))
        score = sum(text.count(w) for w in words)
        if score:
            res.append({"type": "note", "score": score, **n})
    return sorted(res, key=lambda x: -x["score"])[:k]


def index_text() -> str:
    lines = [f"- recette `{r['id']}` v{r['version']} [{r['statut']}, code {'présent' if r['code'] else 'absent'}, "
             f"{r['cas_valides']} cas] — {r['nom']} : {r['description']}" for r in list_recipes()]
    lines += [f"- note `{n['id']}` ({n['objet']}) — {n['titre']}" for n in list_notes()]
    return "\n".join(lines) or "(bibliothèque vide)"
