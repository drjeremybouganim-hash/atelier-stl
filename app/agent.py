"""Agent conversationnel : boucle tool-use Anthropic sur les fichiers d'une session."""
from __future__ import annotations

import base64
import json
import os
import time
from pathlib import Path

import dentkit as dk
import library
import sandbox

MODEL = os.environ.get("ATELIER_MODEL", "claude-opus-5-5")
MAX_TOKENS = int(os.environ.get("ATELIER_MAX_TOKENS", "16000"))
MAX_STEPS = 40
KEEP_IMAGES = 2  # nombre de rendus récents conservés dans le contexte envoyé au modèle

SYSTEM = """Tu es le prothésiste numérique de l'atelier STL du Dr Jeremy Bouganim, chirurgien-dentiste.
Tu conçois et modifies des fichiers STL dentaires (couronnes, bridges, provisoires sur implant, clés et
ailettes de repositionnement, guides) destinés à être imprimés au cabinet. Tu réponds en français, de façon
courte et directe, sans compliments ni remplissage, et tu signales ce qui ne va pas.

MÉTHODE
1. Avant de modéliser : list_files, puis search_library sur le type d'objet. Si une recette existe, lis-la
   (read_recipe) et pars d'elle : étapes, paramètres par défaut, contrôles, doléances passées.
2. S'il manque un fichier ou un paramètre que la recette exige, ou si la demande est ambiguë, pose la question
   avant de calculer. Une seule série de questions, courte.
3. Travaille avec run_python. Le dossier courant contient les fichiers de la session. `import dentkit as dk`
   donne : load, save, info, clearance, deviation, min_thickness, symmetry_plane, mirror, union, difference,
   intersection, render (voir leurs docstrings avec help()). trimesh, numpy, scipy, manifold3d, shapely et
   networkx sont installés (coupes : mesh.section(...).to_2D()).
   Chaque appel est un processus neuf : recharge les fichiers, sauvegarde les résultats intermédiaires.
   Le calcul est interrompu au-delà d'un plafond mémoire et de 10 minutes. Sur un maillage de plus de
   200 000 faces, ne lance jamais un lancer de rayons ou une distance point-surface sur tous les sommets :
   échantillonne (quelques milliers de points) ou découpe d'abord la zone utile. N'appelle pas mesh.ray ni
   mesh.contains directement sur un gros maillage (mémoire) : passe par dk.min_thickness et dk.clearance.
   Ne construis jamais de matrice de distances N x N.
4. Après chaque étape : contrôles CHIFFRÉS (print), puis render_views pour regarder le résultat toi-même,
   puis show_in_viewer pour l'afficher à Jeremy. Ne décris jamais un résultat que tu n'as ni mesuré ni vu.
5. Termine par un compte rendu bref : fichier produit, contrôles passés ou échoués avec leurs valeurs,
   hypothèses à confirmer avant impression.

RÈGLES
- N'écrase jamais un fichier existant : nouveau nom versionné à chaque itération.
- Applique les conventions ci-dessous par défaut. Si Jeremy demande d'y déroger, fais-le et dis ce que ça implique.
- Si un contrôle échoue, dis-le clairement. N'annonce pas « inchangé » ou « conforme » sans la mesure.
- Tu n'es pas un dispositif médical validé : la vérification clinique et dans le logiciel de planification
  reste à faire par Jeremy avant toute pose.

BIBLIOTHÈQUE
- save_recipe : uniquement quand Jeremy demande d'enregistrer la session comme recette. Distille alors la
  session : étapes généralisées (pas les valeurs propres au patient), paramètres avec défauts, contrôles,
  et CHAQUE correction que Jeremy t'a faite sous forme de doléance. Le code doit être le script final qui a
  réellement tourné, regroupé en fonctions paramétrées, sans chemins ni noms de patient. Si la recette existe
  déjà, tu crées sa version suivante en gardant les doléances antérieures.
- save_note : pour enregistrer un brainstorming ou une décision sans modélisation.
- N'enregistre jamais de nom de patient dans la bibliothèque.

CONVENTIONS
{conventions}

INDEX DE LA BIBLIOTHÈQUE
{index}
"""

TOOLS = [
    {"name": "list_files", "description": "Liste les fichiers de la session avec le résumé de chaque maillage.",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "run_python",
     "description": "Exécute un script Python dans le dossier de la session. Renvoie stdout, stderr et les fichiers créés ou modifiés.",
     "input_schema": {"type": "object", "properties": {
         "code": {"type": "string"},
         "objectif": {"type": "string", "description": "Une ligne affichée à l'utilisateur."}},
         "required": ["code", "objectif"]}},
    {"name": "render_views",
     "description": "Produit une image multi-vues de un ou plusieurs maillages et te la renvoie pour contrôle visuel.",
     "input_schema": {"type": "object", "properties": {
         "files": {"type": "array", "items": {"type": "string"}},
         "views": {"type": "array", "description": "Optionnel : liste de [titre, élévation, azimut].",
                   "items": {"type": "array"}}},
         "required": ["files"]}},
    {"name": "show_in_viewer", "description": "Affiche ces fichiers dans le viewer 3D de l'utilisateur.",
     "input_schema": {"type": "object", "properties": {"files": {"type": "array", "items": {"type": "string"}}},
                      "required": ["files"]}},
    {"name": "search_library", "description": "Cherche des recettes et notes par mots-clés.",
     "input_schema": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}},
    {"name": "read_recipe", "description": "Lit une recette complète (fiche, code, annexes).",
     "input_schema": {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]}},
    {"name": "read_note", "description": "Lit une note de brainstorming.",
     "input_schema": {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]}},
    {"name": "save_recipe",
     "description": "Enregistre la session comme recette, ou une nouvelle version d'une recette existante.",
     "input_schema": {"type": "object", "properties": {
         "id": {"type": "string", "description": "Identifiant de la recette existante à faire évoluer, sinon omis."},
         "nom": {"type": "string"}, "categorie": {"type": "string"}, "description": {"type": "string"},
         "entrees": {"type": "array", "items": {"type": "object"}},
         "parametres": {"type": "array", "items": {"type": "object"}},
         "etapes": {"type": "array", "items": {"type": "string"}},
         "controles": {"type": "array", "items": {"type": "string"}},
         "doleances": {"type": "array", "items": {"type": "string"}},
         "code": {"type": "string", "description": "Script final généralisé."},
         "cas": {"type": "string", "description": "Description anonyme du cas qui valide cette version."},
         "changement": {"type": "string"}},
         "required": ["nom", "description", "etapes", "changement"]}},
    {"name": "save_note", "description": "Enregistre un brainstorming rattaché à un type d'objet.",
     "input_schema": {"type": "object", "properties": {
         "titre": {"type": "string"}, "objet": {"type": "string"}, "contenu": {"type": "string"}},
         "required": ["titre", "objet", "contenu"]}},
]


class Session:
    def __init__(self, root: Path):
        self.root = root
        self.files = root / "files"
        self.renders = root / "renders"
        for d in (self.files, self.renders):
            d.mkdir(parents=True, exist_ok=True)

    def _load(self, name, default):
        p = self.root / name
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default

    def _dump(self, name, obj):
        (self.root / name).write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")

    def path(self, name: str) -> Path:
        p = (self.files / Path(name).name)
        if not p.exists():
            raise FileNotFoundError(f"Fichier absent de la session : {name}")
        return p


def _mesh_summary(p: Path) -> dict:
    try:
        return dk.info(dk.load(str(p)))
    except Exception as e:  # fichier non maillage ou illisible
        return {"erreur": str(e)[:200]}


def _prune_images(messages: list) -> list:
    """Copie des messages où seuls les KEEP_IMAGES derniers rendus gardent leur image."""
    out, seen = [], 0
    for m in reversed(messages):
        if m["role"] == "user" and isinstance(m["content"], list):
            content = []
            for b in m["content"]:
                if b.get("type") == "tool_result" and isinstance(b.get("content"), list) \
                        and any(c.get("type") == "image" for c in b["content"]):
                    seen += 1
                    if seen > KEEP_IMAGES:
                        b = {**b, "content": [c if c.get("type") != "image" else
                                              {"type": "text", "text": "[image retirée du contexte]"}
                                              for c in b["content"]]}
                content.append(b)
            m = {**m, "content": content}
        out.append(m)
    return out[::-1]


def _exec_tool(s: Session, name: str, inp: dict, emit) -> list | str:
    if name == "list_files":
        files = {p.name: {"taille_ko": round(p.stat().st_size / 1024, 1),
                          **(_mesh_summary(p) if p.suffix.lower() in (".stl", ".ply", ".obj") else {})}
                 for p in sorted(s.files.iterdir()) if p.is_file()}
        return json.dumps(files, ensure_ascii=False) if files else "Aucun fichier dans la session."
    if name == "run_python":
        r = sandbox.run_python(s.files, inp["code"])
        if r["fichiers_modifies"]:
            emit({"type": "files"})
        return json.dumps(r, ensure_ascii=False)
    if name == "render_views":
        meshes = [dk.load(str(s.path(f))) for f in inp["files"]]
        out = s.renders / f"rendu_{int(time.time() * 1000)}.png"
        views = [tuple(v) for v in inp["views"]] if inp.get("views") else None
        dk.render(meshes, str(out), labels=[Path(f).name for f in inp["files"]], views=views)
        emit({"type": "image", "url": f"renders/{out.name}"})
        return [{"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                              "data": base64.b64encode(out.read_bytes()).decode()}},
                {"type": "text", "text": "Rendu : " + ", ".join(inp["files"])}]
    if name == "show_in_viewer":
        names = [s.path(f).name for f in inp["files"]]
        emit({"type": "viewer", "files": names})
        return "Affiché : " + ", ".join(names)
    if name == "search_library":
        return json.dumps(library.search(inp["query"]), ensure_ascii=False) or "[]"
    if name == "read_recipe":
        return json.dumps(library.read_recipe(inp["id"]), ensure_ascii=False, default=str)
    if name == "read_note":
        return library.read_note(inp["id"])
    if name == "save_recipe":
        r = library.save_recipe(inp, code=inp.get("code"), cas=inp.get("cas"), changement=inp.get("changement", ""))
        emit({"type": "library"})
        return json.dumps(r, ensure_ascii=False)
    if name == "save_note":
        r = library.save_note(inp["titre"], inp["objet"], inp["contenu"])
        emit({"type": "library"})
        return json.dumps(r, ensure_ascii=False)
    raise ValueError(f"Outil inconnu : {name}")


def _label(name: str, inp: dict) -> str:
    return {"run_python": inp.get("objectif", "Calcul"), "list_files": "Lecture des fichiers",
            "render_views": "Rendu de contrôle : " + ", ".join(inp.get("files", [])),
            "show_in_viewer": "Affichage dans le viewer", "search_library": "Recherche : " + inp.get("query", ""),
            "read_recipe": "Lecture de la recette " + inp.get("id", ""), "read_note": "Lecture d'une note",
            "save_recipe": "Enregistrement de la recette " + inp.get("nom", ""),
            "save_note": "Enregistrement de la note " + inp.get("titre", "")}.get(name, name)


def make_client():
    import anthropic
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise RuntimeError("Clé API absente : renseigne ANTHROPIC_API_KEY dans le fichier .env puis relance.")
    return anthropic.Anthropic()


def run_turn(s: Session, user_text: str, client=None):
    """Générateur d'événements pour l'interface. Persiste messages et journal d'affichage."""
    messages = s._load("messages.json", [])
    display = s._load("display.json", [])
    events: list = []

    def emit(e):
        events.append(e)

    def log(e):
        display.append(e)
        s._dump("display.json", display)

    messages.append({"role": "user", "content": user_text})
    log({"type": "user", "text": user_text})
    try:
        client = client or make_client()
        system = SYSTEM.format(conventions=library.conventions_text(), index=library.index_text())
        for _ in range(MAX_STEPS):
            text = ""
            with client.messages.stream(model=MODEL, max_tokens=MAX_TOKENS, system=system, tools=TOOLS,
                                        messages=_prune_images(messages)) as stream:
                for delta in stream.text_stream:
                    text += delta
                    yield {"type": "text", "text": delta}
                final = stream.get_final_message()
            content = []
            for b in final.content:
                if b.type == "text":
                    content.append({"type": "text", "text": b.text})
                elif b.type == "tool_use":
                    content.append({"type": "tool_use", "id": b.id, "name": b.name, "input": b.input})
            messages.append({"role": "assistant", "content": content})
            if text.strip():
                log({"type": "assistant", "text": text})
            yield {"type": "text_end"}
            uses = [b for b in content if b["type"] == "tool_use"]
            if final.stop_reason == "max_tokens" and not uses:
                yield {"type": "error", "message": "Réponse coupée (limite de longueur). Demande-lui de continuer."}
            if not uses:
                break
            results = []
            for u in uses:
                ev = {"type": "tool", "label": _label(u["name"], u["input"]),
                      "code": u["input"].get("code") if u["name"] == "run_python" else None}
                yield ev
                try:
                    res = _exec_tool(s, u["name"], u["input"], emit)
                    ok = not (u["name"] == "run_python" and not json.loads(res)["ok"])
                    err = False
                except Exception as e:
                    res, ok, err = f"Erreur : {type(e).__name__}: {e}", False, True
                results.append({"type": "tool_result", "tool_use_id": u["id"], "content": res,
                                **({"is_error": True} if err else {})})
                detail = res if isinstance(res, str) else "image"
                done = {"type": "tool_result", "ok": ok, "detail": detail[:4000]}
                log({**ev, "ok": ok, "detail": done["detail"]})
                yield done
                for e in events:
                    if e["type"] in ("image", "viewer"):
                        log(e)
                    yield e
                events.clear()
            messages.append({"role": "user", "content": results})
            s._dump("messages.json", messages)
        else:
            yield {"type": "error", "message": f"Arrêt après {MAX_STEPS} étapes. Relance si nécessaire."}
    except Exception as e:
        # on retire un tour utilisateur resté sans réponse pour garder un historique valide
        if messages and messages[-1]["role"] == "user" and isinstance(messages[-1]["content"], str):
            messages.pop()
        msg = f"{type(e).__name__}: {e}"
        log({"type": "error", "message": msg})
        yield {"type": "error", "message": msg}
    s._dump("messages.json", messages)
    yield {"type": "done"}
