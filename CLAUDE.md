# Atelier STL

Application de conception et de retouche de STL dentaires pilotée par un agent conversationnel.
Auteur et seul créateur de recettes pour l'instant : Jeremy, chirurgien-dentiste et développeur autodidacte.
Lire `README.md` pour l'installation, l'organisation et les limites connues.

## Objectif

1. Aujourd'hui : outil local mono-utilisateur. Jeremy modélise ses cas en conversation et enregistre chaque
   session réussie comme recette réutilisable.
2. Ensuite : plateforme hébergée où d'autres dentistes utilisent les recettes validées pour produire des
   éléments imprimables au cabinet. Le partage de recettes entre dentistes viendra après.

Conséquence pour le code : une recette doit rester autonome, versionnée, avec auteur, cas de test et
contrôles chiffrés. Ne pas introduire de dépendance qui empêcherait de la partager plus tard.

## Façon de travailler avec Jeremy

- Répondre en français, tutoiement, court et direct. Pas de compliments, pas de remplissage.
- Signaler les failles et dire non quand c'est justifié. Ne rien valider sans vérification.
- Poser la question quand une demande clinique est ambiguë, plutôt que deviner.

## Commandes

    python -m venv .venv && .venv/bin/pip install -r requirements.txt
    .venv/bin/python tests/test_atelier.py                       # doit afficher 41/41 (ou plus)
    .venv/bin/python -m uvicorn server:app --app-dir app --port 8765

## Règles de développement

- Toute nouvelle fonction de `app/dentkit.py` arrive avec un test chiffré dans `tests/test_atelier.py`.
- Lancer les tests avant chaque commit. Ne pas committer si un contrôle échoue.
- Ne jamais committer `.env`, `sessions/`, ni aucun STL ou image de patient. Aucun nom de patient dans le dépôt.
- Le bac à sable (`app/sandbox.py`) n'est pas isolé : ne pas exposer le serveur hors de localhost tant
  qu'il n'est pas remplacé par un conteneur par utilisateur.
- Le prompt système de l'agent est dans `app/agent.py`. Les règles métier vont dans
  `library/conventions.yaml`, pas dans le prompt.

## Règles de modélisation (sessions sur des STL, dans l'app ou ici)

- Lire `library/conventions.yaml` et la recette concernée dans `library/recettes/` avant de commencer.
- Ne jamais modifier un fichier d'origine : nouveau fichier versionné à chaque itération.
- Chaque résultat est contrôlé par des mesures (étanchéité, jeux, épaisseurs, écart des zones protégées),
  pas seulement par une image. Ne jamais annoncer « inchangé » sans la mesure.
- Une session de modélisation réussie se termine par la mise à jour de la recette : étapes généralisées,
  paramètres, contrôles, code final dans `code.py`, et chaque correction de Jeremy ajoutée aux doléances.
  Utiliser `library.save_recipe` pour que l'ancienne version soit archivée.
- Une nouvelle règle générale exprimée par Jeremy va dans `library/conventions.yaml`.

## État au 2 décembre 2026

- v0 testée avec un client simulé. La boucle de l'agent n'a pas encore tourné contre l'API réelle :
  c'est la première chose à vérifier.
- Les cinq recettes initiales sont des fiches sans code, reconstituées depuis d'anciennes conversations.
- Le moteur de retouche de couronne (adjust_clearance, displace_zone, set_cement_space…) existe dans un
  zip du 17/11 que Jeremy possède : à réintégrer dans `library/recettes/corrections-de-couronne/code.py`.

## Suite prévue, dans l'ordre

1. Premier échange réel avec l'API, corriger ce qui casse.
2. Traiter un vrai cas par recette pour écrire et enregistrer son code.
3. Gestion des longues conversations (résumé ou troncature de l'historique).
4. Viewer : coupes, mesure de distance, carte de couleurs des écarts.
5. Avant tout hébergement : comptes, isolation du bac à sable, hébergeur certifié HDS, avis réglementaire
   sur la qualification en dispositif médical.
