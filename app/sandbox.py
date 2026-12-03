"""Bac à sable v0 : exécute le code Python de l'agent dans le dossier de la session.

ATTENTION : c'est un simple sous-processus avec délai maximal, sans isolation système.
Acceptable pour un usage local mono-utilisateur ; à remplacer par un conteneur isolé
avant tout hébergement multi-utilisateurs.
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import psutil

APP_DIR = Path(__file__).resolve().parent
MAX_OUT = 6000


def _ram_limit() -> int:
    """Plafond mémoire du code exécuté : ATELIER_MAX_RAM_GO, sinon 35 % de la RAM, borné à 6 Go."""
    env = os.environ.get("ATELIER_MAX_RAM_GO")
    if env:
        return int(float(env) * 2**30)
    return int(min(6 * 2**30, 0.35 * psutil.virtual_memory().total))


def _tree_rss(pid: int) -> int:
    try:
        p = psutil.Process(pid)
        return sum(q.memory_info().rss for q in [p, *p.children(recursive=True)])
    except psutil.Error:
        return 0


def _kill_tree(pid: int) -> None:
    try:
        p = psutil.Process(pid)
        for q in [*p.children(recursive=True), p]:
            try:
                q.kill()
            except psutil.Error:
                pass
    except psutil.Error:
        pass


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
    limit = _ram_limit()
    with tempfile.TemporaryFile("w+", encoding="utf-8", errors="replace") as fo, \
            tempfile.TemporaryFile("w+", encoding="utf-8", errors="replace") as fe:
        proc = subprocess.Popen([sys.executable, str(script)], cwd=files_dir, env=env, stdout=fo, stderr=fe)
        timed_out, killed_ram, peak = False, False, 0
        while proc.poll() is None:
            time.sleep(0.25)
            rss = _tree_rss(proc.pid)
            peak = max(peak, rss)
            if rss > limit:
                killed_ram = True
            elif time.time() - t0 > timeout:
                timed_out = True
            if killed_ram or timed_out:
                _kill_tree(proc.pid)
                proc.wait()
        fo.seek(0); fe.seek(0)
        out, err, code_ret = fo.read(), fe.read(), proc.returncode
    if killed_ram:
        err += (f"\nMémoire dépassée ({peak / 2**30:.1f} Go > limite {limit / 2**30:.1f} Go) : exécution interrompue. "
                "Réduis le calcul : échantillonne les points, simplifie le maillage pour la mesure, traite par morceaux.")
        code_ret = -1
    if timed_out:
        err += f"\nDélai dépassé ({timeout} s) : exécution interrompue."
        code_ret = -1
    after = _snapshot(files_dir)
    changed = sorted(n for n, s in after.items() if before.get(n) != s)

    def clip(s: str) -> str:
        return s if len(s) <= MAX_OUT else s[: MAX_OUT // 2] + "\n[... sortie tronquée ...]\n" + s[-MAX_OUT // 2:]

    return {"ok": code_ret == 0, "code_retour": code_ret, "stdout": clip(out), "stderr": clip(err),
            "fichiers_modifies": changed, "duree_s": round(time.time() - t0, 1), "timeout": timed_out,
            "memoire_depassee": killed_ram, "pic_memoire_go": round(peak / 2**30, 2),
            "script": script.name}
