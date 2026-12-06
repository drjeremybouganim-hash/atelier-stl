#!/bin/sh
# macOS / Linux : sh lancer.sh
cd "$(dirname "$0")"
command -v python3 >/dev/null || { echo "Python 3 introuvable : installe-le depuis python.org puis relance."; exit 1; }
[ -f .env ] || echo "Attention : pas de fichier .env, l'agent ne pourra pas répondre (voir README)."
if [ ! -d .venv ]; then
  echo "Première installation : création de l'environnement Python..."
  python3 -m venv .venv || exit 1
fi
echo "Vérification des dépendances (plusieurs minutes la première fois, rien ne s'affiche pendant ce temps)..."
.venv/bin/pip install -q -r requirements.txt || { echo "Installation des dépendances échouée : copie le message ci-dessus."; exit 1; }
# moteur de rayons rapide, facultatif : ignoré s'il n'existe pas pour cette machine
.venv/bin/pip install -q embreex 2>/dev/null || true
if command -v lsof >/dev/null && lsof -i :8765 >/dev/null 2>&1; then
  echo "L'application tourne déjà : ouverture de http://localhost:8765"
  command -v open >/dev/null && open http://localhost:8765
  exit 0
fi
echo "Démarrage : l'application s'ouvre sur http://localhost:8765 (Ctrl+C pour arrêter)."
(sleep 2; command -v open >/dev/null && open http://localhost:8765 || true) &
.venv/bin/python -m uvicorn server:app --app-dir app --port 8765
