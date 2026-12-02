# Atelier STL — v0

Application locale : conversation avec un agent prothésiste, viewer 3D, exécution Python sur tes STL,
bibliothèque de recettes qui s'enrichit à chaque session.

## Installation

1. Python 3.10 ou plus récent.
2. Copier `.env.example` en `.env` et y coller ta clé API Anthropic.
3. Lancer `./lancer.sh` (macOS, Linux) ou `lancer.bat` (Windows). Le premier lancement installe les dépendances.
4. Ouvrir http://localhost:8765

## Utilisation

- Déposer les STL dans la fenêtre, décrire la demande, corriger au fil de l'eau.
- « Enregistrer comme recette » : l'agent distille la session (étapes, paramètres, contrôles, tes corrections,
  code final) dans `library/recettes/<id>/`. Si la recette existe, il crée la version suivante ;
  l'ancienne est archivée dans `versions/`.
- « Enregistrer comme note » : garde un brainstorming dans `library/notes/`.
- Une recette passe de « brouillon » à « validée » quand elle a du code et au moins 3 cas enregistrés.

## Organisation

    app/dentkit.py      boîte à outils géométrique offerte à l'agent (mesures, miroir, booléens, rendu)
    app/agent.py        boucle de l'agent et ses outils ; le prompt système est en tête de fichier
    app/sandbox.py      exécution du code généré
    app/library.py      recettes, notes, recherche
    app/server.py       serveur web
    library/            conventions.yaml, recettes/, notes/  -> à versionner avec git
    sessions/           une session = ses fichiers, ses scripts, son historique
    tests/              python tests/test_atelier.py

## Limites connues de la v0

- La boucle de l'agent a été testée avec un client simulé, pas contre l'API réelle.
- Les cinq recettes initiales sont des fiches sans code : le code des conversations d'origine n'a pas été
  conservé. Il sera réécrit et enregistré au premier cas traité avec chaque recette.
- Le « bac à sable » est un sous-processus local sans isolation. Ne pas exposer ce serveur sur Internet.
- Pas de gestion de la longueur des conversations : sur une très longue session, ouvrir une nouvelle session
  en repartant du dernier fichier.
- Les STL de patients restent sur ton poste, mais les rendus et les mesures partent vers l'API Anthropic.
  Utiliser des noms de fichiers sans identité de patient.
- Outil de conception non validé comme dispositif médical : contrôle clinique et dans le logiciel de
  planification avant toute pose.
