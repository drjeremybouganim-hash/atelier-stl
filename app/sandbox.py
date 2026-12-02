"""Bac à sable v0 : exécute le code Python de l'agent dans le dossier de la session.

ATTENTION : c'est un simple sous-processus avec délai maximal, sans isolation système.
Acceptable pour un usage local mono-utilisateur ; à remplacer par un conteneur isolé
avant tout hébergement multi-utilisateurs.
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
MAX_OUT = 6000


def _snapshot(d: Path) -> dict:
    return {p.name: (p.stat().st_mtime_ns, p.stat().st_size) for p in d.iterdir() if p.is_file()}


def run_python(files_dir: Path, code: str, timeout: int = 600) -> dict:
    files_dir.mkdir(parents=True, exist_ok=True)
    scripts = files_dir.parent / "scripts"
    scripts.mkdir(exist_ok=True)
    script = scripts / f"run_{int(time.time() * 1000)}.py"
    script.write_text(code, encoding="utf-8")
    before = _snapshot(files_dir)
    env = dict(os.environ)
    env["PYTHONPATH"] = str(APP_DIR) + os.pathsep + env.get("PYTHONPATH", "")
    env["MPLBACKEND"] = "Agg"
    env.pop("ANTHROPIC_API_KEY", None)  # la clé n'a rien à faire dans le code exécuté
    t0 = time.time()
    try:
        r = subprocess.run([sys.executable, str(script)], cwd=files_dir, env=env,
                           capture_output=True, text=True, timeout=timeout)
        out, err, code_ret, timed_out = r.stdout, r.stderr, r.returncode, False
    except subprocess.TimeoutExpired as e:
        out = (e.stdout or b"").decode("utf-8", "replace") if isinstance(e.stdout, bytes) else (e.stdout or "")
        err = f"Délai dépassé ({timeout} s) : exécution interrompue."
        code_ret, timed_out = -1, True
    after = _snapshot(files_dir)
    changed = sorted(n for n, s in after.items() if before.get(n) != s)

    def clip(s: str) -> str:
        return s if len(s) <= MAX_OUT else s[: MAX_OUT // 2] + "\n[... sortie tronquée ...]\n" + s[-MAX_OUT // 2:]

    return {"ok": code_ret == 0, "code_retour": code_ret, "stdout": clip(out), "stderr": clip(err),
            "fichiers_modifies": changed, "duree_s": round(time.time() - t0, 1), "timeout": timed_out,
            "script": script.name}
