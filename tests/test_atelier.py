"""Tests de la v0. Lancement : python tests/test_atelier.py (depuis la racine du projet)."""
import json
import shutil
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace as NS

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))

import numpy as np
import trimesh

import dentkit as dk
import library
import sandbox

TMP = Path(tempfile.mkdtemp())
ok = []


def check(name, cond, detail=""):
    ok.append(bool(cond))
    print(("OK   " if cond else "ECHEC"), name, detail)


# ---------------------------------------------------------------- dentkit
box = trimesh.creation.box(extents=(10, 8, 6))
sph = trimesh.creation.icosphere(subdivisions=3, radius=3.0)
i = dk.info(box)
check("info volume", abs(i["volume_mm3"] - 480) < 1e-6 and i["etanche"], i["volume_mm3"])

far = sph.copy(); far.apply_translation([9.0, 0, 0])      # surface sphère à x=6, face boîte à x=5 -> jeu 1.0
_, c = dk.clearance(far, box)
check("clearance espace", abs(c.min() - 1.0) < 0.02, round(float(c.min()), 4))
near = sph.copy(); near.apply_translation([7.5, 0, 0])    # pénètre de 0.5
_, c = dk.clearance(near, box)
check("clearance interférence", abs(c.min() + 0.5) < 0.02, round(float(c.min()), 4))

d = dk.deviation(box, box.copy())
check("deviation identique", d["max_mm"] < 1e-6, d)
moved = box.copy(); moved.vertices[moved.vertices[:, 2] > 0] += [0, 0, 0.3]
d = dk.deviation(box, moved)
check("deviation détecte 0.3", abs(d["max_mm"] - 0.3) < 0.02, d)
d = dk.deviation(box, moved, region=lambda p: p[:, 2] < -2.9)
check("deviation zone protégée", d["max_mm"] < 1e-6, d)

_, t = dk.min_thickness(box)
check("min_thickness", abs(t.min() - 6.0) < 0.05, round(float(t.min()), 3))
# gros maillage : coque sphérique d'épaisseur 2 mm, 655 360 faces -> mesure sur copie simplifiée, mémoire bornée
outer = trimesh.creation.icosphere(subdivisions=7, radius=12.0); inner = trimesh.creation.icosphere(subdivisions=7, radius=10.0); inner.invert()
shell = trimesh.util.concatenate([outer, inner])
import resource
_, t = dk.min_thickness(shell)
pic = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 2**20
check("min_thickness gros maillage", abs(np.median(t) - 2.0) < 0.05 and abs(t.min() - 2.0) < 0.15 and len(t) > 1900 and pic < 3.0,
      f"médiane {np.median(t):.3f}, min {t.min():.3f}, {len(t)} rayons, pic processus {pic:.2f} Go")

# arcade synthétique symétrique par rapport à un plan connu, puis déplacée
rng = np.random.default_rng(1)
parts = []
for k, a in enumerate(np.linspace(0.25, 1.45, 5)):
    s = trimesh.creation.icosphere(subdivisions=2, radius=2.5 + 0.4 * k)
    s.apply_scale([1, 1.2, 1.5])
    for sign in (1, -1):
        p = s.copy(); p.apply_translation([sign * 22 * np.sin(a), 22 * np.cos(a), 0.5 * k]); parts.append(p)
arch = trimesh.util.concatenate(parts)
R = trimesh.transformations.rotation_matrix(0.4, [0.2, 0.3, 1.0]); R[:3, 3] = [5, -3, 2]
arch.apply_transform(R)
pl = dk.symmetry_plane(arch)
n_true = R[:3, :3] @ np.array([1.0, 0, 0])
ang = np.degrees(np.arccos(min(1, abs(pl["normale"] @ n_true))))
off = abs((pl["point"] - R[:3, 3]) @ n_true)
check("symmetry_plane", ang < 0.5 and off < 0.1, f"angle {ang:.3f}°, décalage {off:.3f} mm, rms {pl['rms_mm']}")

tooth = parts[0].copy(); tooth.apply_transform(R)
other = parts[1].copy(); other.apply_transform(R)
mir = dk.mirror(tooth, pl["point"], pl["normale"])
dev = dk.deviation(other, mir)
check("mirror tombe sur la controlatérale", dev["max_mm"] < 0.2 and mir.is_watertight and mir.volume > 0, dev)

u = dk.union(box, near)
check("union étanche", u.is_watertight and u.volume > box.volume, round(float(u.volume), 1))
check("intersection nulle si séparés", abs(dk.intersection(box, far).volume) < 1e-9)
png = dk.render([box, near], str(TMP / "r.png"), labels=["boîte", "sphère"])
check("render", Path(png).stat().st_size > 20000)

# ---------------------------------------------------------------- bac à sable
fd = TMP / "s" / "files"; fd.mkdir(parents=True)
box.export(fd / "box.stl")
r = sandbox.run_python(fd, "import dentkit as dk\nm=dk.load('box.stl')\nm.apply_scale(2)\nprint(dk.save(m,'box_v2.stl')['volume_mm3'])")
check("sandbox exécution", r["ok"] and "3840" in r["stdout"] and r["fichiers_modifies"] == ["box_v2.stl"], r["stdout"].strip())
r = sandbox.run_python(fd, "raise ValueError('boom')")
check("sandbox erreur remontée", not r["ok"] and "boom" in r["stderr"])
r = sandbox.run_python(fd, "import time; time.sleep(5)", timeout=1)
check("sandbox délai", r["timeout"] and not r["ok"])
os_env = __import__("os").environ
os_env["ATELIER_MAX_RAM_GO"] = "0.3"
r = sandbox.run_python(fd, "import numpy as np, time\na=[np.ones(40_000_000) for _ in range(8)]\ntime.sleep(20)")
check("sandbox plafond mémoire", r["memoire_depassee"] and not r["ok"] and r["duree_s"] < 15 and "Mémoire dépassée" in r["stderr"], f"pic {r['pic_memoire_go']} Go en {r['duree_s']} s")
del os_env["ATELIER_MAX_RAM_GO"]
r = sandbox.run_python(fd, "import os; print(os.environ.get('ANTHROPIC_API_KEY'))")
check("sandbox sans clé API", "None" in r["stdout"])

# ---------------------------------------------------------------- bibliothèque (copie temporaire)
lib = TMP / "library"; shutil.copytree(ROOT / "library", lib)
library.ROOT, library.RECETTES, library.NOTES, library.CONVENTIONS = lib, lib / "recettes", lib / "notes", lib / "conventions.yaml"
check("5 recettes initiales", len(library.list_recipes()) == 5)
check("recherche", library.search("miroir ailettes")[0]["id"] == "flipper-miroir-ailettes")
r1 = library.save_recipe({"nom": "Clé test", "description": "d", "etapes": ["a"]}, code="print(1)", cas="cas 1", changement="création")
r2 = library.save_recipe({"id": "cle-test", "nom": "Clé test", "doleances": ["trop épais"]}, cas="cas 2", changement="doléance")
r3 = library.save_recipe({"id": "cle-test", "nom": "Clé test"}, cas="cas 3", changement="3e cas")
full = library.read_recipe("cle-test")
check("versions", (r1["version"], r2["version"], r3["version"]) == (1, 2, 3) and (lib / "recettes/cle-test/versions/v2/recette.yaml").exists())
check("statut validée après 3 cas + code", r2["statut"] == "brouillon" and r3["statut"] == "validée")
check("champs conservés entre versions", full["etapes"] == ["a"] and full["doleances"] == ["trop épais"] and full["code"] == "print(1)")
try:
    library.save_recipe({"nom": "Incomplète"}); bad = False
except ValueError:
    bad = True
check("recette incomplète refusée", bad)
library.save_note("Idées clé", "clé de repositionnement", "v1"); library.save_note("Idées clé", "clé", "v2")
check("note complétée sans écrasement", "v1" in library.read_note("idees-cle") and "v2" in library.read_note("idees-cle"))

# ---------------------------------------------------------------- agent (client simulé) + serveur
import agent  # noqa: E402
import server  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402


class FakeStream:
    def __init__(self, msg): self.msg = msg
    def __enter__(self): return self
    def __exit__(self, *a): return False
    @property
    def text_stream(self): return iter([b.text for b in self.msg.content if b.type == "text"])
    def get_final_message(self): return self.msg


class FakeClient:
    """Rejoue un scénario : liste, calcul, rendu, affichage, enregistrement, conclusion."""
    def __init__(self):
        self.calls = []
        self.script = [
            [("list_files", {})],
            [("run_python", {"objectif": "Doubler la boîte", "code": "import dentkit as dk\nm=dk.load('box.stl'); m.apply_scale(2); print(dk.save(m,'box_v2.stl'))"}),
             ("read_recipe", {"id": "inexistante"})],
            [("render_views", {"files": ["box.stl", "box_v2.stl"]}), ("show_in_viewer", {"files": ["box_v2.stl"]})],
            [("save_recipe", {"nom": "Boîte doublée", "description": "test", "etapes": ["doubler"], "changement": "création", "code": "print(2)", "cas": "boîte"})],
            [],
        ]
        self.messages = self

    def stream(self, **kw):
        self.calls.append(kw)
        step = self.script[len(self.calls) - 1]
        content = [NS(type="text", text=f"Étape {len(self.calls)}. ")]
        content += [NS(type="tool_use", id=f"tu_{len(self.calls)}_{k}", name=n, input=i) for k, (n, i) in enumerate(step)]
        return FakeStream(NS(content=content, stop_reason="tool_use" if step else "end_turn"))


server.SESSIONS = TMP / "sessions"; server.SESSIONS.mkdir()
fake = FakeClient(); server.CLIENT = fake
c = TestClient(server.app)
check("page d'accueil", c.get("/").status_code == 200 and "Atelier STL" in c.get("/").text)
sid = c.post("/api/sessions", json={}).json()["id"]
up = c.post(f"/api/sessions/{sid}/upload", files=[("files", ("box.stl", (fd / "box.stl").read_bytes()))]).json()
check("upload", up["saved"] == ["box.stl"])
check("nom de fichier dangereux neutralisé", c.get(f"/api/sessions/{sid}/files/..%2F..%2Fmeta.json").status_code == 404)
check("session inconnue", c.get("/api/sessions/zzzzzzzzzzzz").status_code == 404)
resp = c.post(f"/api/sessions/{sid}/chat", json={"message": "Double la boîte"})
evs = [json.loads(l) for l in resp.text.splitlines() if l.strip()]
types = [e["type"] for e in evs]
check("flux complet", types[-1] == "done" and "error" not in types, types.count("tool"))
check("6 outils exécutés", types.count("tool") == 6 and types.count("tool_result") == 6)
res = [e for e in evs if e["type"] == "tool_result"]
check("erreur d'outil remontée sans casser la boucle", [r["ok"] for r in res] == [True, True, False, True, True, True])
check("événements viewer / image / bibliothèque", {"viewer", "image", "library", "files"} <= set(types))
s = c.get(f"/api/sessions/{sid}").json()
check("fichier produit listé", "box_v2.stl" in [f["name"] for f in s["files"]])
check("journal persistant", [e["type"] for e in s["display"]].count("tool") == 6 and s["meta"]["titre"] == "Double la boîte")
img = [e for e in evs if e["type"] == "image"][0]["url"]
check("rendu servi", c.get(f"/api/sessions/{sid}/{img}").headers["content-type"] == "image/png")
check("recette enregistrée par l'agent", any(r["id"] == "boite-doublee" for r in c.get("/api/library").json()["recettes"]))
msgs = json.loads((server.SESSIONS / sid / "messages.json").read_text())
roles = [m["role"] for m in msgs]
check("alternance des rôles", roles == ["user", "assistant"] * 5, len(roles))
ids_use = [b["id"] for m in msgs if m["role"] == "assistant" for b in m["content"] if b["type"] == "tool_use"]
ids_res = [b["tool_use_id"] for m in msgs if m["role"] == "user" and isinstance(m["content"], list) for b in m["content"]]
check("chaque tool_use a son tool_result", ids_use == ids_res)
check("système contient conventions et index", "6,12 mm" in fake.calls[0]["system"] and "flipper-miroir-ailettes" in fake.calls[0]["system"])

# élagage des images : 4 rendus -> 2 images conservées
m4 = [{"role": "user", "content": [{"type": "tool_result", "tool_use_id": str(k), "content": [{"type": "image", "source": {}}, {"type": "text", "text": "x"}]}]} for k in range(4)]
kept = sum(c_["type"] == "image" for m in agent._prune_images(m4) for b in m["content"] for c_ in b["content"])
check("élagage des images", kept == 2 and sum(c_["type"] == "image" for m in m4 for b in m["content"] for c_ in b["content"]) == 4)

# sans clé API : message clair, historique resté valide
server.CLIENT = None
import os; os.environ.pop("ANTHROPIC_API_KEY", None)
sid2 = c.post("/api/sessions", json={}).json()["id"]
evs = [json.loads(l) for l in c.post(f"/api/sessions/{sid2}/chat", json={"message": "test"}).text.splitlines()]
check("clé absente signalée", any(e["type"] == "error" and "ANTHROPIC_API_KEY" in e["message"] for e in evs))
check("historique non pollué", json.loads((server.SESSIONS / sid2 / "messages.json").read_text()) == [])

shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{sum(ok)}/{len(ok)} contrôles passés")
sys.exit(0 if all(ok) else 1)
